from __future__ import annotations

import json
import os
import platform
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from pydantic import BaseModel

from support_agent.agent import SupportAgent
from support_agent.diagnostics import ping_host, resolve_dns
from support_agent.models import DiagnosticStatus

from .models import (
    ActionId,
    CreateTicketRequest,
    SignedTask,
    TaskResultSubmission,
    TaskStatus,
    TicketView,
)
from .policy import validate_task_parameters
from .security import sign_request, verify_payload_signature

DEFAULT_CONFIG = Path.home() / ".support-agent" / "endpoint.json"


class EndpointSettings(BaseModel):
    server_url: str
    device_id: str
    device_secret: str
    allow_http: bool = False
    poll_interval_seconds: float = 5.0

    @classmethod
    def load(cls, path: str | Path | None = None) -> "EndpointSettings":
        config_path = Path(path or os.getenv("SUPPORT_ENDPOINT_CONFIG", DEFAULT_CONFIG))
        if config_path.is_file():
            return cls.model_validate_json(config_path.read_text(encoding="utf-8"))
        values = {
            "server_url": os.getenv("SUPPORT_SERVER_URL"),
            "device_id": os.getenv("SUPPORT_DEVICE_ID"),
            "device_secret": os.getenv("SUPPORT_DEVICE_SECRET"),
        }
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise RuntimeError(f"missing endpoint configuration: {', '.join(missing)}")
        return cls(
            **values,
            allow_http=os.getenv("SUPPORT_ALLOW_HTTP") == "1",
            poll_interval_seconds=float(os.getenv("SUPPORT_POLL_INTERVAL", "5")),
        )

    def save(self, path: str | Path | None = None) -> Path:
        config_path = Path(path or DEFAULT_CONFIG)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        try:
            os.chmod(config_path, 0o600)
        except OSError:
            pass
        return config_path


class ControlClient:
    def __init__(self, settings: EndpointSettings) -> None:
        self.settings = settings
        parsed = urlparse(settings.server_url)
        if parsed.scheme != "https" and not settings.allow_http and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("endpoint requires HTTPS except for explicit local development")
        self.base_url = settings.server_url.rstrip("/")

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, bytes]:
        body = json.dumps(payload, separators=(",", ":")).encode() if payload is not None else b""
        timestamp = str(int(time.time()))
        nonce = secrets.token_urlsafe(18)
        headers = {
            "X-Device-Id": self.settings.device_id,
            "X-Timestamp": timestamp,
            "X-Nonce": nonce,
            "X-Signature": sign_request(self.settings.device_secret, method, path, timestamp, nonce, body),
        }
        if payload is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body if payload is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 204:
                return 204, b""
            raise RuntimeError(f"control server returned {exc.code}: {exc.read().decode(errors='replace')}") from exc

    def poll_task(self) -> SignedTask | None:
        status_code, body = self._request("GET", f"/v1/devices/{self.settings.device_id}/tasks/next")
        return None if status_code == 204 else SignedTask.model_validate_json(body)

    def submit_result(self, task_id: str, submission: TaskResultSubmission) -> None:
        status_code, _ = self._request(
            "POST",
            f"/v1/devices/{self.settings.device_id}/tasks/{task_id}/results",
            submission.model_dump(mode="json"),
        )
        if status_code != 204:
            raise RuntimeError(f"unexpected result status: {status_code}")

    def submit_ticket(self, payload: CreateTicketRequest) -> TicketView:
        status_code, body = self._request(
            "POST",
            f"/v1/devices/{self.settings.device_id}/tickets",
            payload.model_dump(mode="json"),
        )
        if status_code != 201:
            raise RuntimeError(f"unexpected ticket status: {status_code}")
        return TicketView.model_validate_json(body)


def task_signing_payload(task: SignedTask) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "device_id": task.device_id,
        "action": task.action.value,
        "parameters": task.parameters,
        "requires_consent": task.requires_consent,
        "created_at": task.created_at.isoformat(),
        "expires_at": task.expires_at.isoformat(),
    }


def validate_signed_task(task: SignedTask, settings: EndpointSettings) -> None:
    if task.device_id != settings.device_id:
        raise ValueError("task targets a different device")
    if task.expires_at <= datetime.now(timezone.utc):
        raise ValueError("task has expired")
    if not verify_payload_signature(settings.device_secret, task_signing_payload(task), task.signature):
        raise ValueError("task signature is invalid")
    validate_task_parameters(task.action, task.parameters)


def execute_allowlisted_action(action: ActionId, parameters: dict[str, Any]) -> TaskResultSubmission:
    validated = validate_task_parameters(action, parameters)
    try:
        if action == ActionId.NETWORK_SNAPSHOT:
            return TaskResultSubmission(
                status=TaskStatus.COMPLETED,
                output=SupportAgent().run(**validated).model_dump(mode="json"),
            )
        if action == ActionId.PING_HOST:
            result = ping_host(validated["target"])
            return TaskResultSubmission(
                status=TaskStatus.COMPLETED,
                output=result.model_dump(mode="json"),
                error=result.error,
            )
        if action == ActionId.DNS_LOOKUP:
            result = resolve_dns(validated["domain"])
            return TaskResultSubmission(
                status=TaskStatus.COMPLETED,
                output=result.model_dump(mode="json"),
                error=result.error,
            )
        if action == ActionId.FLUSH_DNS:
            return _flush_dns_with_verification(validated["domain"])
    except Exception as exc:
        return TaskResultSubmission(
            status=TaskStatus.FAILED,
            error=f"approved action failed: {type(exc).__name__}: {exc}",
        )
    return TaskResultSubmission(status=TaskStatus.FAILED, error="action is not implemented")


def execute_task(
    task: SignedTask,
    settings: EndpointSettings,
    *,
    interactive: bool = False,
    consent_prompt: Callable[[str], bool] | None = None,
) -> TaskResultSubmission:
    try:
        validate_signed_task(task, settings)
    except ValueError as exc:
        return TaskResultSubmission(status=TaskStatus.FAILED, error=str(exc))
    if task.requires_consent:
        if not interactive:
            return TaskResultSubmission(status=TaskStatus.CONSENT_REQUIRED, error="Action requires consent on the endpoint.")
        prompt = consent_prompt or _default_consent_prompt
        if not prompt(f"Allow Support-Agent to run {task.action.value}?"):
            return TaskResultSubmission(status=TaskStatus.DECLINED, error="User declined the action.")
    return execute_allowlisted_action(task.action, task.parameters)


def _flush_dns_with_verification(domain: str) -> TaskResultSubmission:
    before = resolve_dns(domain)
    if before.status == DiagnosticStatus.PASSED:
        return TaskResultSubmission(
            status=TaskStatus.COMPLETED,
            output={
                "before": before.model_dump(mode="json"),
                "action": "not_needed",
                "after": None,
                "verified_fixed": True,
            },
        )
    if platform.system().lower() != "windows":
        return TaskResultSubmission(
            status=TaskStatus.FAILED,
            output={"before": before.model_dump(mode="json")},
            error="flush_dns is currently implemented only for Windows",
        )
    completed = subprocess.run(
        ["ipconfig", "/flushdns"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        shell=False,
    )
    after = resolve_dns(domain)
    verified = completed.returncode == 0 and after.status == DiagnosticStatus.PASSED
    return TaskResultSubmission(
        status=TaskStatus.COMPLETED if verified else TaskStatus.FAILED,
        output={
            "before": before.model_dump(mode="json"),
            "action": {"id": "flush_dns", "return_code": completed.returncode},
            "after": after.model_dump(mode="json"),
            "verified_fixed": verified,
        },
        error=None if verified else "DNS did not pass verification after the action",
    )


def _default_consent_prompt(message: str) -> bool:
    return input(f"{message} [y/N] ").strip().lower() in {"y", "yes"}


def run_poll_loop(settings: EndpointSettings, *, interactive: bool = False) -> None:
    client = ControlClient(settings)
    while True:
        try:
            task = client.poll_task()
            if task is not None:
                client.submit_result(task.task_id, execute_task(task, settings, interactive=interactive))
        except Exception as exc:
            print(f"Endpoint polling error: {type(exc).__name__}: {exc}")
        time.sleep(settings.poll_interval_seconds)
