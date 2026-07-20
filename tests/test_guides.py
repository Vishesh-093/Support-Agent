from __future__ import annotations

from pathlib import Path

from support_agent.guides import (
    GuideRepository,
    PlatformProfile,
    build_teaching_plan,
    format_teaching_plan,
    resolve_asset,
)
from support_agent.models import DiagnosisCode


def test_verified_windows_11_dns_guide_is_selected() -> None:
    profile = PlatformProfile("windows", "11", "test profile")
    guide = GuideRepository().find(DiagnosisCode.LIKELY_DNS_ISSUE, profile)

    assert guide is not None
    assert guide.id == "win11-dns-cache-001"
    assert guide.verified is True
    assert guide.risk_level == "low"


def test_unknown_issue_does_not_invent_a_guide() -> None:
    plan = build_teaching_plan(
        DiagnosisCode.LOCAL_NETWORK_ISSUE,
        os_name="windows",
        os_version="11",
    )

    assert plan.status == "escalate"
    assert plan.guide is None
    assert "Do not invent steps" in plan.reason


def test_version_mismatch_escalates() -> None:
    plan = build_teaching_plan(
        DiagnosisCode.LIKELY_DNS_ISSUE,
        os_name="windows",
        os_version="10",
    )

    assert plan.status == "escalate"
    assert plan.guide is None


def test_guide_images_exist_inside_package() -> None:
    plan = build_teaching_plan(
        DiagnosisCode.LIKELY_DNS_ISSUE,
        os_name="windows",
        os_version="11",
    )
    assert plan.guide is not None

    paths = [
        Path(resolve_asset(step.image_asset))
        for step in plan.guide.steps
        if step.image_asset is not None
    ]
    assert len(paths) == 3
    assert all(path.is_file() and path.suffix == ".svg" for path in paths)


def test_missing_video_is_stated_instead_of_invented() -> None:
    plan = build_teaching_plan(
        DiagnosisCode.LIKELY_DNS_ISSUE,
        os_name="windows",
        os_version="11",
    )

    rendered = format_teaching_plan(plan)
    assert "Verified video: none registered" in rendered


def test_asset_path_traversal_is_rejected() -> None:
    try:
        resolve_asset("../secret.txt")
    except ValueError as exc:
        assert "inside the package" in str(exc)
    else:
        raise AssertionError("path traversal should be rejected")
