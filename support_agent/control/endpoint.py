from __future__ import annotations

import json
import os
import platform
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlparse

from pydantic import BaseModel

from support_agent.agent import SupportAgent
from support_agent.diagnostics import ping_host, resolve_dns
from support_agent.models import DiagnosticStatus

from .models import ActionId, SignedTask, TaskResultSubmission, TaskStatus
from .policy import validate_task_parameters
from .security import generate_request_nonce, sign_request, verify_payload_signature


class EndpointSettings(BaseModel):
    server_url: str
    device_id: str
    device_secret: str
    allow_http: bool = False
    poll_interval_seconds: float = 5.0

    @classmethod
    def from_environment(cls) -> "EndpointSettings":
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


class ControlClient:
    def __init__(self, settings: EndpointSettings) -> None:
        self.settings = settings
        parsed = urlparse(settings.server_url)
        if parsed.scheme != "https" and not settings.allow_http and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("endpoint requires HTTPS except for explicit local development")
        self.base_url = settings.server_url.rstrip("/")

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, bytes]:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8") if payload is not None else b""
        timestamp = str(int(time.time()))
        nonce = generate_request_nonce()
        headers = {
            "X-Device-Id": self.settings.device_id,
            "X-Timestamp": timestamp,
            "X-Request-Nonce": nonce,
            "X-Signature": sign_request(
                self.settings.device_secret,
                method,
                path,
                timestamp,
                nonce,
                body,
            ),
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
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"control server returned {exc.code}: {detail}") from exc

    def poll_task(self) -> SignedTask | None:
        path = f"/v1/devices/{self.settings.device_id}/tasks/next"
        status_code, body = self._request("GET", path)
        if status_code == 204:
            return None
        return SignedTask.model_validate_json(body)

    def submit_result(self, task_id: str, submission: TaskResultSubmission) -> None:
        path = f"/v1/devices/{self.settings.device_id}/tasks/{task_id}/results"
        status_code, _ = self._request("POST", path, submission.model_dump(mode="json"))
        if status_code != 204:
            raise RuntimeError(f"unexpected result status: {status_code}")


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


def execute_task(task: SignedTask, settings: EndpointSettings, *, interactive: bool = False, consent_prompt: Callable[[str], bool] | None = None) -> TaskResultSubmission:
    try:
        validate_signed_task(task, settings)
    except ValueError as exc:
        return TaskResultSubmission(status=TaskStatus.FAILED, error=str(exc))

    if task.requires_consent:
        if not interactive:
            return TaskResultSubmission(status=TaskStatus.CONSENT_REQUIRED, error="This action requires consent on the endpoint device.")
        prompt = consent_prompt or _default_consent_prompt
        if not prompt(f"Allow Support-Agent to run {task.action.value}?"):
            return TaskResultSubmission(status=TaskStatus.DECLINED, error="User declined the action.")

    try:
        if task.action == ActionId.NETWORK_SNAPSHOT:
            report = SupportAgent().run(**task.parameters)
            return TaskResultSubmission(status=TaskStatus.COMPLETED, output=report.model_dump(mode="json"))
        if task.action == ActionId.PING_HOST:
            result = ping_host(task.parameters["target"])
            status = TaskStatus.COMPLETED if result.status != DiagnosticStatus.UNKNOWN else TaskStatus.FAILED
            return TaskResultSubmission(status=status, output=result.model_dump(mode="json"), error=result.error)
        if task.action == ActionId.DNS_LOOKUP:
            result = resolve_dns(task.parameters["domain"])
            status = TaskStatus.COMPLETED if result.status != DiagnosticStatus.UNKNOWN else TaskStatus.FAILED
            return TaskResultSubmission(status=status, output=result.model_dump(mode="json"), error=result.error)
        if task.action == ActionId.FLUSH_DNS:
            return _flush_dns_with_verification(task.parameters["domain"])
    except Exception as exc:
        return TaskResultSubmission(status=TaskStatus.FAILED, error=f"approved action failed: {type(exc).__name__}: {exc}")

    return TaskResultSubmission(status=TaskStatus.FAILED, error="action is not implemented")


def _flush_dns_with_verification(domain: str) -> TaskResultSubmission:
    before = resolve_dns(domain)
    if before.status == DiagnosticStatus.PASSED:
        return TaskResultSubmission(status=TaskStatus.COMPLETED, output={"before": before.model_dump(mode="json"), "action": "not_needed", "after": None})
    if platform.system().lower() != "windows":
        return TaskResultSubmission(status=TaskStatus.FAILED, output={"before": before.model_dump(mode="json")}, error="flush_dns is currently implemented only for Windows")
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
            "action": {"id": "flush_dns", "return_code": completed.returncode, "completed": completed.returncode == 0},
            "after": after.model_dump(mode="json"),
            "verified_fixed": verified,
        },
        error=None if verified else "DNS did not pass verification after the approved action",
    )


def _default_consent_prompt(message: str) -> bool:
    answer = input(f"{message} [y/N] ").strip().lower()
    return answer in {"y", "yes"}


def run_poll_loop(settings: EndpointSettings, *, interactive: bool = False) -> None:
    client = ControlClient(settings)
    while True:
        task = client.poll_task()
        if task is not None:
            result = execute_task(task, settings, interactive=interactive)
            client.submit_result(task.task_id, result)
        time.sleep(settings.poll_interval_seconds)
