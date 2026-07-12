from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from support_agent.control.endpoint import EndpointSettings, validate_signed_task
from support_agent.control.models import ActionId, SignedTask
from support_agent.control.policy import ACTION_POLICIES, validate_task_parameters
from support_agent.control.security import sign_payload, sign_request, verify_request_signature
from support_agent.control.store import ControlStore


def test_request_signature_is_bound_to_body() -> None:
    secret = "device-secret"
    timestamp = str(int(time.time()))
    signature = sign_request(secret, "POST", "/v1/result", timestamp, b"one")

    assert verify_request_signature(secret, "POST", "/v1/result", timestamp, b"one", signature)
    assert not verify_request_signature(secret, "POST", "/v1/result", timestamp, b"two", signature)


def test_request_signature_rejects_old_timestamp() -> None:
    timestamp = str(int(time.time()) - 1000)
    signature = sign_request("secret", "GET", "/x", timestamp)
    assert not verify_request_signature("secret", "GET", "/x", timestamp, b"", signature)


def test_policy_rejects_shell_injection() -> None:
    with pytest.raises(ValueError):
        validate_task_parameters(ActionId.PING_HOST, {"target": "1.1.1.1;whoami"})


def test_policy_rejects_unknown_parameters() -> None:
    with pytest.raises(ValueError):
        validate_task_parameters(ActionId.DNS_LOOKUP, {"domain": "example.com", "command": "whoami"})


def test_flush_dns_requires_endpoint_consent() -> None:
    assert ACTION_POLICIES[ActionId.FLUSH_DNS].requires_consent is True
    assert ACTION_POLICIES[ActionId.PING_HOST].requires_consent is False


def test_store_claims_each_task_only_once(tmp_path: Path) -> None:
    store = ControlStore(tmp_path / "control.sqlite")
    store.register_device("device-001", "Test device")
    created = store.create_task(
        "device-001",
        ActionId.PING_HOST,
        {"target": "1.1.1.1"},
        False,
        300,
    )

    first = store.claim_next_task("device-001")
    second = store.claim_next_task("device-001")

    assert first is not None and first.task_id == created.task_id
    assert second is None


def test_signed_task_rejects_parameter_tampering() -> None:
    settings = EndpointSettings(
        server_url="http://localhost:8765",
        device_id="device-001",
        device_secret="secret",
        allow_http=True,
    )
    payload = {
        "task_id": "task-1",
        "device_id": "device-001",
        "action": "ping_host",
        "parameters": {"target": "1.1.1.1"},
        "requires_consent": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
    }
    task = SignedTask(**payload, signature=sign_payload("secret", payload))
    validate_signed_task(task, settings)

    task.parameters["target"] = "8.8.8.8"
    with pytest.raises(ValueError):
        validate_signed_task(task, settings)


def test_endpoint_refuses_plain_http_to_remote_server() -> None:
    settings = EndpointSettings(
        server_url="http://support.example.com",
        device_id="device-001",
        device_secret="secret",
    )
    from support_agent.control.endpoint import ControlClient

    with pytest.raises(ValueError):
        ControlClient(settings)
