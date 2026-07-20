from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from support_agent.control.endpoint import EndpointSettings
from support_agent.control.models import ActionId, SignedTask, TaskResultSubmission, TaskStatus
from support_agent.guides import build_teaching_plan as build_real_teaching_plan
from support_agent.models import (
    Diagnosis,
    DiagnosisCode,
    DiagnosticResult,
    DiagnosticStatus,
    SupportReport,
)
from support_agent.user_ui import create_user_app


class FakeClient:
    def __init__(self) -> None:
        self.submissions: list[tuple[str, TaskResultSubmission]] = []

    def poll_task(self):
        return None

    def submit_result(self, task_id: str, submission: TaskResultSubmission) -> None:
        self.submissions.append((task_id, submission))


def sample_report(code: DiagnosisCode = DiagnosisCode.LIKELY_DNS_ISSUE) -> SupportReport:
    return SupportReport(
        diagnostics=[
            DiagnosticResult(
                test="dns_resolution",
                status=DiagnosticStatus.FAILED,
                target="example.com",
                duration_ms=2,
                error="lookup failed",
                evidence="DNS resolution failed for example.com.",
            )
        ],
        diagnosis=Diagnosis(
            code=code,
            confidence=0.9,
            facts=["DNS resolution failed."],
            recommended_action="Clear the DNS cache and verify again.",
        ),
    )


def pending_flush_task() -> SignedTask:
    now = datetime.now(timezone.utc)
    return SignedTask(
        task_id="task-consent-1",
        device_id="device-001",
        action=ActionId.FLUSH_DNS,
        parameters={"domain": "example.com"},
        requires_consent=True,
        created_at=now,
        expires_at=now + timedelta(minutes=5),
        signature="test-signature",
    )


def test_standalone_console_renders() -> None:
    app = create_user_app(start_background=False)
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "Standalone local mode" in response.text
    assert "Run local diagnosis" in response.text


def test_verified_guide_and_local_image_are_rendered(monkeypatch) -> None:
    monkeypatch.setattr(
        "support_agent.user_ui.build_teaching_plan",
        lambda code: build_real_teaching_plan(code, os_name="windows", os_version="11"),
    )
    app = create_user_app(start_background=False)
    app.state.console.last_report = sample_report()
    with TestClient(app) as client:
        page = client.get("/")
        image = client.get("/guide-image/win11-dns-cache-001/1")
    assert "Clear the DNS client cache" in page.text
    assert "No approved video is registered" in page.text
    assert image.status_code == 200
    assert image.headers["content-type"].startswith("image/svg+xml")


def test_form_actions_require_csrf_token() -> None:
    app = create_user_app(start_background=False)
    with TestClient(app) as client:
        response = client.post("/diagnose?csrf=wrong-token", follow_redirects=False)
    assert response.status_code == 403


def test_user_can_approve_a_pending_action(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = EndpointSettings(
        server_url="http://127.0.0.1:8765",
        device_id="device-001",
        device_secret="secret",
        allow_http=True,
    )
    fake_client = FakeClient()

    def fake_executor(*args, **kwargs) -> TaskResultSubmission:
        return TaskResultSubmission(
            status=TaskStatus.COMPLETED,
            output={"verified_fixed": True},
        )

    app = create_user_app(
        settings,
        client=fake_client,
        executor=fake_executor,
        start_background=False,
    )
    app.state.console.pending_task = pending_flush_task()
    token = app.state.console.csrf_token

    with TestClient(app) as client:
        page = client.get("/")
        response = client.post(f"/approve?csrf={token}", follow_redirects=False)

    assert "Approval required" in page.text
    assert response.status_code == 303
    assert app.state.console.pending_task is None
    assert fake_client.submissions[0][0] == "task-consent-1"
    assert fake_client.submissions[0][1].status == TaskStatus.COMPLETED


def test_user_can_decline_a_pending_action(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = EndpointSettings(
        server_url="http://127.0.0.1:8765",
        device_id="device-001",
        device_secret="secret",
        allow_http=True,
    )
    fake_client = FakeClient()
    app = create_user_app(settings, client=fake_client, start_background=False)
    app.state.console.pending_task = pending_flush_task()
    token = app.state.console.csrf_token

    with TestClient(app) as client:
        response = client.post(f"/decline?csrf={token}", follow_redirects=False)

    assert response.status_code == 303
    assert fake_client.submissions[0][1].status == TaskStatus.DECLINED


def test_status_api_does_not_expose_device_secret() -> None:
    settings = EndpointSettings(
        server_url="http://127.0.0.1:8765",
        device_id="device-001",
        device_secret="super-secret",
        allow_http=True,
    )
    app = create_user_app(settings, client=FakeClient(), start_background=False)
    with TestClient(app) as client:
        response = client.get("/api/status")
    assert response.status_code == 200
    assert "super-secret" not in response.text
    assert response.json()["device_id"] == "device-001"
