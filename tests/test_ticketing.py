from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from support_agent.control.models import (
    CreateTicketRequest,
    TicketSeverity,
    TicketStatus,
    TicketView,
)
from support_agent.control.server import ServerSettings, create_app
from support_agent.control.store import ControlStore
from support_agent.models import Diagnosis, DiagnosisCode, DiagnosticResult, DiagnosticStatus, SupportReport
from support_agent.solver import SolveOutcome
from support_agent.ticketing import bounded_error_log, make_ticket_request
from support_agent.user_portal import create_user_app


def sample_report() -> SupportReport:
    return SupportReport(
        diagnostics=[
            DiagnosticResult(
                test="dns_resolution",
                status=DiagnosticStatus.FAILED,
                target="example.com",
                duration_ms=2,
                evidence="DNS resolution failed for example.com.",
                error="lookup failed",
            )
        ],
        diagnosis=Diagnosis(
            code=DiagnosisCode.LIKELY_DNS_ISSUE,
            confidence=0.9,
            facts=["DNS failed while other connectivity evidence was available."],
            uncertainty=["Resolver policy may be managed centrally."],
            recommended_action="Use a verified DNS repair or escalate.",
        ),
    )


def test_error_log_redacts_secrets_and_is_bounded() -> None:
    lines = [f"line-{index}" for index in range(60)] + ["token=very-secret-value"]
    cleaned = bounded_error_log(lines, maximum_lines=50)
    assert len(cleaned) == 50
    assert "very-secret-value" not in cleaned[-1]
    assert "[REDACTED]" in cleaned[-1]


def test_ticket_request_contains_clear_stop_reason_and_evidence() -> None:
    request = make_ticket_request(
        user_request="Websites do not open",
        stop_reason="Verified fix did not pass the follow-up test.",
        user_message="I could not verify the repair, so I created a ticket.",
        report=sample_report(),
        attempted_actions=[{"action": "flush_dns", "status": "failed"}],
        error_log=["DNS did not pass verification"],
    )
    assert "Why self-service stopped" in request.it_summary
    assert request.diagnostics[0]["test"] == "dns_resolution"
    assert request.attempted_actions[0]["action"] == "flush_dns"


def test_store_persists_ticket_and_lifecycle(tmp_path: Path) -> None:
    store = ControlStore(tmp_path / "control.sqlite", "m" * 32)
    store.register_device("device-001", "Test PC")
    ticket = store.create_ticket(
        "device-001",
        CreateTicketRequest(
            user_request="Cannot connect",
            severity=TicketSeverity.MEDIUM,
            stop_reason="No approved automatic fix.",
            user_message="Escalated to IT.",
            it_summary="Verified network issue; no approved automatic fix.",
        ),
    )
    assert ticket.status == TicketStatus.OPEN
    forwarded = store.record_ticket_forwarding(ticket.ticket_id, forwarded=True, error=None)
    assert forwarded.status == TicketStatus.FORWARDED
    resolved = store.set_ticket_status(ticket.ticket_id, TicketStatus.RESOLVED)
    assert resolved.status == TicketStatus.RESOLVED


def test_server_creates_ticket_even_when_email_not_configured(tmp_path: Path) -> None:
    settings = ServerSettings(
        database_path=str(tmp_path / "server.sqlite"),
        admin_token="admin-token",
        bootstrap_token="bootstrap-token",
        master_key="m" * 32,
        allow_http=True,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        register = client.post(
            "/v1/devices/register",
            json={"device_id": "device-001", "display_name": "Test PC"},
            headers={"X-Bootstrap-Token": "bootstrap-token"},
        )
        assert register.status_code == 200
        secret = register.json()["device_secret"]

        from support_agent.control.endpoint import ControlClient, EndpointSettings

        control = ControlClient(
            EndpointSettings(
                server_url="http://testserver",
                device_id="device-001",
                device_secret=secret,
                allow_http=True,
            )
        )
        control.base_url = "http://testserver"

        # Test the route through a signed request using the same signing primitives.
        from support_agent.control.security import sign_request
        import json, secrets, time

        payload = CreateTicketRequest(
            user_request="Cannot browse",
            stop_reason="No verified repair available.",
            user_message="Ticket created.",
            it_summary="DNS evidence attached.",
        ).model_dump(mode="json")
        body = json.dumps(payload, separators=(",", ":")).encode()
        timestamp = str(int(time.time()))
        nonce = secrets.token_urlsafe(18)
        path = "/v1/devices/device-001/tickets"
        response = client.post(
            path,
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Device-Id": "device-001",
                "X-Timestamp": timestamp,
                "X-Nonce": nonce,
                "X-Signature": sign_request(secret, "POST", path, timestamp, nonce, body),
            },
        )
        assert response.status_code == 201
        assert response.json()["status"] == "open"
        assert "not configured" in response.json()["forward_error"]


def test_user_portal_auto_escalates_and_shows_ticket() -> None:
    outcome = SolveOutcome(
        status="escalate",
        user_request="Internet is broken",
        report=sample_report(),
        stop_reason="No approved automatic repair mapping.",
        user_message="I cannot continue safely; I will create a ticket.",
        error_log=["diagnostic boundary reached"],
    )

    class FakeClient:
        def poll_task(self):
            return None

        def submit_ticket(self, payload):
            return TicketView(
                ticket_id="ticket-test123",
                device_id="device-001",
                user_request=payload.user_request,
                severity=payload.severity,
                status=TicketStatus.FORWARDED,
                stop_reason=payload.stop_reason,
                user_message=payload.user_message,
                it_summary=payload.it_summary,
                diagnostics=payload.diagnostics,
                attempted_actions=payload.attempted_actions,
                error_log=payload.error_log,
                metadata=payload.metadata,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                forwarded_at=datetime.now(timezone.utc),
            )

    from support_agent.control.endpoint import EndpointSettings

    settings = EndpointSettings(
        server_url="http://127.0.0.1:8765",
        device_id="device-001",
        device_secret="secret",
        allow_http=True,
    )
    app = create_user_app(settings, client=FakeClient(), start_background=False)
    token = app.state.portal.csrf_token
    with patch("support_agent.user_portal.analyze_support_request", return_value=outcome):
        with TestClient(app) as client:
            response = client.post(
                f"/solve?csrf={token}",
                content="request=Internet+is+broken",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                follow_redirects=True,
            )
    assert response.status_code == 200
    assert "ticket-test123" in response.text
    assert "Why self-service could not continue" in response.text
    assert "diagnostic boundary reached" in response.text
