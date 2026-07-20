from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from .models import SupportReport


def format_report(report: SupportReport) -> str:
    lines = ["Support-Agent diagnostic report", "", "Verified findings:"]
    for result in report.diagnostics:
        lines.append(f"- {result.test}: {result.status.value} — {result.evidence}")

    lines.extend(
        [
            "",
            f"Likely diagnosis: {report.diagnosis.code.value}",
            f"Confidence: {report.diagnosis.confidence:.0%}",
        ]
    )

    if report.diagnosis.uncertainty:
        lines.append("Uncertainty:")
        lines.extend(f"- {item}" for item in report.diagnosis.uncertainty)

    lines.extend(["", f"Recommended action: {report.diagnosis.recommended_action}"])
    return "\n".join(lines)


def save_incident(report: SupportReport, directory: str | Path = "incidents") -> Path:
    incident_directory = Path(directory)
    incident_directory.mkdir(parents=True, exist_ok=True)
    path = incident_directory / f"incident-{uuid4().hex[:12]}.json"
    path.write_text(json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8")
    return path
