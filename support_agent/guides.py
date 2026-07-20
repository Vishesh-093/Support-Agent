from __future__ import annotations

import platform
from dataclasses import dataclass
from datetime import date
from importlib.resources import files
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

from .models import DiagnosisCode


class GuideStep(BaseModel):
    title: str
    instruction: str
    image_asset: str | None = None


class VerifiedGuide(BaseModel):
    id: str
    title: str
    issue_code: DiagnosisCode
    os_name: str
    os_versions: list[str]
    risk_level: Literal["low", "medium", "high"]
    verified: bool
    reviewed_on: date
    reviewed_by: str
    source_name: str
    source_url: str | None = None
    video_url: str | None = None
    steps: list[GuideStep] = Field(min_length=1)
    escalation_conditions: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class PlatformProfile:
    os_name: str
    os_version: str
    evidence: str


@dataclass(frozen=True)
class TeachingPlan:
    status: Literal["available", "no_action", "escalate"]
    profile: PlatformProfile
    guide: VerifiedGuide | None
    reason: str


def detect_platform_profile() -> PlatformProfile:
    system = platform.system().lower()
    if system == "windows":
        raw_version = platform.version()
        try:
            build = int(raw_version.split(".")[-1])
        except ValueError:
            return PlatformProfile("windows", "unknown", f"Windows build could not be parsed from {raw_version!r}.")
        version = "11" if build >= 22000 else "10"
        return PlatformProfile("windows", version, f"Windows build {build} maps to Windows {version}.")

    if system == "darwin":
        version = platform.mac_ver()[0].split(".")[0] or "unknown"
        return PlatformProfile("macos", version, f"macOS major version detected as {version}.")

    if system == "linux":
        release = platform.release() or "unknown"
        return PlatformProfile("linux", release, f"Linux kernel release detected as {release}.")

    return PlatformProfile(system or "unknown", "unknown", "Operating system could not be classified.")


class GuideRepository:
    def __init__(self, catalog_path: str | None = None) -> None:
        self._catalog_path = catalog_path

    def load(self) -> list[VerifiedGuide]:
        if self._catalog_path:
            from pathlib import Path

            payload = Path(self._catalog_path).read_text(encoding="utf-8")
        else:
            payload = files("support_agent").joinpath("content/guides.json").read_text(encoding="utf-8")
        return TypeAdapter(list[VerifiedGuide]).validate_json(payload)

    def find(
        self,
        issue_code: DiagnosisCode,
        profile: PlatformProfile,
        *,
        maximum_risk: Literal["low", "medium"] = "low",
    ) -> VerifiedGuide | None:
        allowed_risks = {"low"} if maximum_risk == "low" else {"low", "medium"}
        candidates = [
            guide
            for guide in self.load()
            if guide.verified
            and guide.issue_code == issue_code
            and guide.os_name == profile.os_name
            and guide.risk_level in allowed_risks
            and (profile.os_version in guide.os_versions or "*" in guide.os_versions)
        ]
        candidates.sort(
            key=lambda guide: (
                profile.os_version not in guide.os_versions,
                -guide.reviewed_on.toordinal(),
            )
        )
        return candidates[0] if candidates else None


def build_teaching_plan(
    diagnosis_code: DiagnosisCode,
    *,
    os_name: str | None = None,
    os_version: str | None = None,
    repository: GuideRepository | None = None,
) -> TeachingPlan:
    profile = (
        PlatformProfile(os_name.lower(), os_version, "Operating system supplied by the caller.")
        if os_name and os_version
        else detect_platform_profile()
    )

    if diagnosis_code == DiagnosisCode.NO_NETWORK_FAULT_DETECTED:
        return TeachingPlan(
            status="no_action",
            profile=profile,
            guide=None,
            reason="The network checks did not prove a supported fault that needs a repair guide.",
        )

    guide = (repository or GuideRepository()).find(diagnosis_code, profile)
    if guide is None:
        return TeachingPlan(
            status="escalate",
            profile=profile,
            guide=None,
            reason=(
                f"No verified low-risk guide matches {diagnosis_code.value} "
                f"on {profile.os_name} {profile.os_version}. Do not invent steps."
            ),
        )

    return TeachingPlan(
        status="available",
        profile=profile,
        guide=guide,
        reason="A verified, version-matched, low-risk guide is available.",
    )


def resolve_asset(asset_path: str) -> str:
    if asset_path.startswith(("/", "\\")) or ".." in asset_path.replace("\\", "/").split("/"):
        raise ValueError("guide asset path must remain inside the package")
    resource = files("support_agent").joinpath(asset_path)
    if not resource.is_file():
        raise FileNotFoundError(f"guide asset does not exist: {asset_path}")
    return str(resource)


def format_teaching_plan(plan: TeachingPlan) -> str:
    lines = [
        "",
        "Self-service repair coach",
        f"Platform evidence: {plan.profile.evidence}",
        f"Decision: {plan.status}",
        f"Reason: {plan.reason}",
    ]
    if plan.guide is None:
        lines.append("Next step: Escalate to IT with the diagnostic report.")
        return "\n".join(lines)

    guide = plan.guide
    lines.extend(
        [
            f"Verified guide: {guide.title}",
            f"Guide ID: {guide.id}",
            f"Reviewed: {guide.reviewed_on.isoformat()} by {guide.reviewed_by}",
            f"Source: {guide.source_name}",
        ]
    )
    if guide.source_url:
        lines.append(f"Reference: {guide.source_url}")

    for index, step in enumerate(guide.steps, start=1):
        lines.append(f"{index}. {step.title}: {step.instruction}")
        if step.image_asset:
            lines.append(f"   Image: {resolve_asset(step.image_asset)}")

    if guide.video_url:
        lines.append(f"Verified video: {guide.video_url}")
    else:
        lines.append("Verified video: none registered; the agent will not invent or search for one.")

    if guide.escalation_conditions:
        lines.append("Escalate when:")
        lines.extend(f"- {condition}" for condition in guide.escalation_conditions)
    return "\n".join(lines)
