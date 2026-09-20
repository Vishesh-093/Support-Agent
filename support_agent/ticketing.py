from __future__ import annotations

import os
import re
import smtplib
from email.message import EmailMessage
from typing import Any

from .control.models import CreateTicketRequest, TicketView
from .models import SupportReport

_SECRET_PATTERNS = (
    re.compile(r"(?i)(password|passwd|token|secret|api[_-]?key)\s*[:=]\s*\S+"),
    re.compile(r"\b(?:sk|ghp|github_pat)_[A-Za-z0-9_-]{12,}\b"),
)


def redact_log_line(value: str, *, limit: int = 1000) -> str:
    text = value.replace("\x00", "").strip()[:limit]
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def bounded_error_log(lines: list[str], *, maximum_lines: int = 50) -> list[str]:
    cleaned = [redact_log_line(line) for line in lines if line and line.strip()]
    return cleaned[-maximum_lines:]


def report_diagnostics(report: SupportReport | None) -> list[dict[str, Any]]:
    if report is None:
        return []
    return [
        {
            "test": item.test,
            "status": item.status.value,
            "target": item.target,
            "evidence": item.evidence,
            "error": redact_log_line(item.error) if item.error else None,
            "duration_ms": item.duration_ms,
            "metadata": item.metadata,
        }
        for item in report.diagnostics
    ]


def make_ticket_request(
    *,
    user_request: str,
    stop_reason: str,
    user_message: str,
    report: SupportReport | None,
    attempted_actions: list[dict[str, Any]] | None = None,
    error_log: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> CreateTicketRequest:
    diagnosis = report.diagnosis if report is not None else None
    facts = diagnosis.facts if diagnosis else []
    uncertainty = diagnosis.uncertainty if diagnosis else []
    diagnosis_text = diagnosis.code.value if diagnosis else "unavailable"
    confidence = f"{diagnosis.confidence:.0%}" if diagnosis else "n/a"
    summary_lines = [
        f"User request: {user_request}",
        f"Why self-service stopped: {stop_reason}",
        f"Diagnosis: {diagnosis_text} (confidence {confidence})",
    ]
    if facts:
        summary_lines.append("Verified facts:")
        summary_lines.extend(f"- {item}" for item in facts[:12])
    if uncertainty:
        summary_lines.append("Uncertainty:")
        summary_lines.extend(f"- {item}" for item in uncertainty[:12])
    if attempted_actions:
        summary_lines.append("Attempted actions:")
        for action in attempted_actions[:12]:
            action_id = action.get("action", "unknown")
            status = action.get("status", "unknown")
            summary_lines.append(f"- {action_id}: {status}")

    return CreateTicketRequest(
        user_request=user_request,
        stop_reason=stop_reason,
        user_message=user_message,
        it_summary="\n".join(summary_lines),
        diagnostics=report_diagnostics(report),
        attempted_actions=(attempted_actions or [])[:20],
        error_log=bounded_error_log(error_log or []),
        metadata=metadata or {},
    )


def format_ticket_email(ticket: TicketView) -> str:
    lines = [
        f"Support-Agent ticket {ticket.ticket_id}",
        f"Device: {ticket.device_id}",
        f"Severity: {ticket.severity.value}",
        "",
        ticket.it_summary,
    ]
    if ticket.error_log:
        lines.extend(["", "Bounded error log:"])
        lines.extend(f"- {line}" for line in ticket.error_log)
    lines.extend(["", f"User-facing response: {ticket.user_message}"])
    return "\n".join(lines)


def forward_ticket_email(ticket: TicketView) -> tuple[bool, str | None]:
    host = os.getenv("SUPPORT_SMTP_HOST")
    recipient = os.getenv("SUPPORT_TICKET_EMAIL")
    sender = os.getenv("SUPPORT_FROM_EMAIL")
    if not host or not recipient or not sender:
        return False, "ticket email forwarding is not configured"

    try:
        port = int(os.getenv("SUPPORT_SMTP_PORT", "587"))
    except ValueError:
        return False, "SUPPORT_SMTP_PORT is invalid"

    message = EmailMessage()
    message["Subject"] = f"[{ticket.severity.value.upper()}] Support-Agent {ticket.ticket_id} — {ticket.device_id}"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(format_ticket_email(ticket))

    username = os.getenv("SUPPORT_SMTP_USERNAME")
    password = os.getenv("SUPPORT_SMTP_PASSWORD")
    try:
        with smtplib.SMTP(host, port, timeout=10) as client:
            client.starttls()
            if username and password:
                client.login(username, password)
            client.send_message(message)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, None
