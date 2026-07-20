from __future__ import annotations

import ipaddress
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from typing import Any, Literal

from .guides import TeachingPlan
from .models import SupportReport
from .reporting import format_report

_PRIVATE_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


@dataclass(frozen=True)
class AdvisorSettings:
    provider: Literal["deterministic", "ollama", "openai_compatible"] = "deterministic"
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None

    @classmethod
    def from_environment(cls) -> "AdvisorSettings":
        return cls(
            provider=os.getenv("SUPPORT_ADVISOR", "deterministic"),
            base_url=os.getenv("SUPPORT_MODEL_URL"),
            model=os.getenv("SUPPORT_MODEL_NAME"),
            api_key=os.getenv("SUPPORT_MODEL_API_KEY"),
        )


def redact_for_external(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: redact_for_external(item) for key, item in value.items() if key.lower() not in {"addresses", "hostname", "username"}}
    if isinstance(value, list):
        return [redact_for_external(item) for item in value]
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            text = match.group(0)
            try:
                address = ipaddress.ip_address(text)
            except ValueError:
                return text
            return "[private-ip]" if not address.is_global else text
        return _PRIVATE_IP.sub(replace, value)[:4000]
    return value


def deterministic_advice(report: SupportReport, plan: TeachingPlan) -> str:
    text = format_report(report)
    if plan.guide:
        text += f"\n\nUse verified guide: {plan.guide.title}. Follow one step at a time and rerun diagnostics afterward."
    elif plan.status == "escalate":
        text += "\n\nNo verified guide matches this evidence. Escalate to IT rather than guessing."
    return text


def advise(report: SupportReport, plan: TeachingPlan, settings: AdvisorSettings | None = None) -> str:
    settings = settings or AdvisorSettings.from_environment()
    if settings.provider == "deterministic":
        return deterministic_advice(report, plan)
    if not settings.base_url or not settings.model:
        raise RuntimeError("SUPPORT_MODEL_URL and SUPPORT_MODEL_NAME are required")

    evidence = report.model_dump(mode="json")
    if settings.provider == "openai_compatible":
        evidence = redact_for_external(evidence)
    prompt = (
        "You are an IT support explainer. Use only the verified JSON evidence and verified guide supplied. "
        "Do not invent causes, commands, buttons, URLs, or successful repairs. Say when evidence is insufficient.\n\n"
        + json.dumps({"report": evidence, "guide": plan.guide.model_dump(mode="json") if plan.guide else None}, separators=(",", ":"))
    )
    if settings.provider == "ollama":
        payload = {"model": settings.model, "stream": False, "messages": [{"role": "user", "content": prompt}]}
        url = settings.base_url.rstrip("/") + "/api/chat"
        response_key = ("message", "content")
    else:
        payload = {"model": settings.model, "messages": [{"role": "user", "content": prompt}], "temperature": 0}
        url = settings.base_url.rstrip("/") + "/v1/chat/completions"
        response_key = ("choices", 0, "message", "content")
    headers = {"Content-Type": "application/json"}
    if settings.api_key:
        headers["Authorization"] = f"Bearer {settings.api_key}"
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=45) as response:
        data = json.loads(response.read())
    current: Any = data
    for key in response_key:
        current = current[key]
    return str(current).strip()
