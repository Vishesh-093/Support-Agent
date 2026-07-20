from __future__ import annotations

import json
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from support_agent.advisor import AdvisorSettings, advise, redact_for_external
from support_agent.control.endpoint import EndpointSettings, execute_task, validate_signed_task
from support_agent.control.models import ActionId, SignedTask, TaskStatus
from support_agent.control.policy import validate_task_parameters
from support_agent.control.security import sign_payload, sign_request
from support_agent.control.server import ServerSettings, create_app
from support_agent.guides import build_teaching_plan, resolve_asset
from support_agent.models import Diagnosis, DiagnosisCode, DiagnosticResult, DiagnosticStatus, SupportReport
from support_agent.safe_fetch import SafeFetcher
from support_agent.server_health import HealthRegistry
from support_agent.validation import validate_host


def make_report(code: DiagnosisCode = DiagnosisCode.LIKELY_DNS_ISSUE) -> SupportReport:
    result = DiagnosticResult(test="dns", status=DiagnosticStatus.FAILED, target="internal.local",
                              duration_ms=1, evidence="DNS failed for 192.168.1.10.")
    diagnosis = Diagnosis(code=code, confidence=.9, facts=[result.evidence], recommended_action="Use verified guide.")
    return SupportReport(diagnostics=[result], diagnosis=diagnosis)


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def signed_headers(secret: str, device_id: str, method: str, path: str, body: bytes = b"", nonce: str = "nonce-1") -> dict[str, str]:
    timestamp = str(int(time.time()))
    return {
        "X-Device-Id": device_id,
        "X-Timestamp": timestamp,
        "X-Nonce": nonce,
        "X-Signature": sign_request(secret, method, path, timestamp, nonce, body),
    }


def test_host_validation_rejects_command_injection() -> None:
    assert validate_host("Example.COM") == "example.com"
    with pytest.raises(ValueError):
        validate_host("example.com;whoami")
    with pytest.raises(ValueError):
        validate_task_parameters(ActionId.DNS_LOOKUP, {"domain": "example.com", "command": "whoami"})


def test_verified_guide_and_assets_exist() -> None:
    plan = build_teaching_plan(DiagnosisCode.LIKELY_DNS_ISSUE, os_name="windows", os_version="11")
    assert plan.status == "available" and plan.guide is not None
    assert all(Path(resolve_asset(step.image_asset)).is_file() for step in plan.guide.steps if step.image_asset)
    unsupported = build_teaching_plan(DiagnosisCode.LOCAL_NETWORK_ISSUE, os_name="windows", os_version="11")
    assert unsupported.status == "escalate" and unsupported.guide is None


def test_external_advisor_redacts_private_addresses() -> None:
    redacted = redact_for_external(make_report().model_dump(mode="json"))
    text = json.dumps(redacted)
    assert "192.168.1.10" not in text
    assert "[private-ip]" in text


def test_deterministic_advisor_never_needs_network() -> None:
    report = make_report()
    plan = build_teaching_plan(report.diagnosis.code, os_name="windows", os_version="11")
    text = advise(report, plan, AdvisorSettings())
    assert "verified guide" in text.lower()


def test_safe_fetch_rejects_http_and_private_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = SafeFetcher({"docs.example.com"})
    with pytest.raises(ValueError):
        fetcher.validate_url("http://docs.example.com/page")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError):
        fetcher.validate_url("https://docs.example.com/page")


def test_health_registry_accepts_only_https(tmp_path: Path) -> None:
    path = tmp_path / "health.json"
    path.write_text('[{"id":"bad","url":"http://example.com"}]')
    with pytest.raises(ValueError):
        HealthRegistry(path)


def test_control_server_end_to_end_and_replay_protection(tmp_path: Path) -> None:
    settings = ServerSettings(database_path=str(tmp_path / "control.db"), admin_token="admin-token",
                              bootstrap_token="bootstrap-token", master_key="m" * 48, allow_http=True)
    client = TestClient(create_app(settings))
    registration = client.post("/v1/devices/register", headers={"X-Bootstrap-Token": "bootstrap-token"},
                               json={"device_id": "device-001", "display_name": "Test PC"})
    assert registration.status_code == 200
    secret = registration.json()["device_secret"]
    created = client.post("/v1/admin/tasks", headers=auth_headers("admin-token"),
                          json={"device_id": "device-001", "action": "dns_lookup",
                                "parameters": {"domain": "example.com"}, "ttl_seconds": 300})
    assert created.status_code == 200
    task_id = created.json()["task_id"]
    path = "/v1/devices/device-001/tasks/next"
    headers = signed_headers(secret, "device-001", "GET", path, nonce="poll-1")
    polled = client.get(path, headers=headers)
    assert polled.status_code == 200
    task = SignedTask.model_validate(polled.json())
    endpoint_settings = EndpointSettings(server_url="http://localhost", device_id="device-001",
                                         device_secret=secret, allow_http=True)
    validate_signed_task(task, endpoint_settings)
    replay = client.get(path, headers=headers)
    assert replay.status_code == 409
    submission = {"status": "completed", "output": {"verified": True},
                  "completed_at": datetime.now(timezone.utc).isoformat()}
    body = json.dumps(submission, separators=(",", ":")).encode()
    result_path = f"/v1/devices/device-001/tasks/{task_id}/results"
    result_headers = signed_headers(secret, "device-001", "POST", result_path, body, nonce="result-1")
    result_headers["Content-Type"] = "application/json"
    submitted = client.post(result_path, content=body, headers=result_headers)
    assert submitted.status_code == 204
    view = client.get(f"/v1/admin/tasks/{task_id}", headers=auth_headers("admin-token"))
    assert view.json()["status"] == "completed"
    assert view.json()["result"]["output"]["verified"] is True


def test_rotation_revocation_and_device_listing(tmp_path: Path) -> None:
    settings = ServerSettings(database_path=str(tmp_path / "control.db"), admin_token="admin-token",
                              bootstrap_token="bootstrap-token", master_key="m" * 48, allow_http=True)
    client = TestClient(create_app(settings))
    registration = client.post("/v1/devices/register", headers={"X-Bootstrap-Token": "bootstrap-token"},
                               json={"device_id": "device-002", "display_name": "Test PC 2"}).json()
    old_secret = registration["device_secret"]
    rotated = client.post("/v1/admin/devices/device-002/rotate", headers=auth_headers("admin-token"))
    assert rotated.status_code == 200 and rotated.json()["device_secret"] != old_secret
    new_secret = rotated.json()["device_secret"]
    path = "/v1/devices/device-002/tasks/next"
    denied_old = client.get(path, headers=signed_headers(old_secret, "device-002", "GET", path, nonce="old"))
    assert denied_old.status_code == 403
    accepted_new = client.get(path, headers=signed_headers(new_secret, "device-002", "GET", path, nonce="new"))
    assert accepted_new.status_code == 204
    assert client.post("/v1/admin/devices/device-002/revoke", headers=auth_headers("admin-token")).status_code == 204
    revoked = client.get(path, headers=signed_headers(new_secret, "device-002", "GET", path, nonce="revoked"))
    assert revoked.status_code == 403
    devices = client.get("/v1/admin/devices", headers=auth_headers("admin-token")).json()
    assert devices[0]["revoked"] is True


def test_consent_required_action_does_not_run_silently() -> None:
    settings = EndpointSettings(server_url="http://localhost", device_id="device-001",
                                device_secret="secret", allow_http=True)
    payload = {"task_id": "task-1", "device_id": "device-001", "action": "flush_dns",
               "parameters": {"domain": "example.com"}, "requires_consent": True,
               "created_at": datetime.now(timezone.utc).isoformat(),
               "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()}
    task = SignedTask(**payload, signature=sign_payload("secret", payload))
    result = execute_task(task, settings, interactive=False)
    assert result.status == TaskStatus.CONSENT_REQUIRED


def test_ping_parser_returns_structured_result() -> None:
    completed = subprocess.CompletedProcess(["ping"], 0, "64 bytes: time=12.4 ms\n0% packet loss", "")
    with patch("support_agent.diagnostics.subprocess.run", return_value=completed):
        from support_agent.diagnostics import ping_host
        result = ping_host("1.1.1.1")
    assert result.status == DiagnosticStatus.PASSED
    assert result.metadata["latency_ms"] == 12.4
