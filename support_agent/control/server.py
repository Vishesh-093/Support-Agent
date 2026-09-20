from __future__ import annotations

import hmac
import os
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel

from support_agent.ticketing import forward_ticket_email

from .models import (
    CreateTaskRequest,
    CreateTicketRequest,
    DeviceCredentialResponse,
    DeviceView,
    RegisterDeviceRequest,
    SignedTask,
    TaskResultSubmission,
    TaskView,
    TicketStatus,
    TicketView,
)
from .policy import ACTION_POLICIES, validate_task_parameters
from .security import sign_payload, verify_request_signature
from .store import ControlStore


class ServerSettings(BaseModel):
    database_path: str = "support-control.db"
    admin_token: str
    bootstrap_token: str
    master_key: str
    allow_http: bool = False

    @classmethod
    def from_environment(cls) -> "ServerSettings":
        required = {
            name: os.getenv(name)
            for name in ("SUPPORT_ADMIN_TOKEN", "SUPPORT_BOOTSTRAP_TOKEN", "SUPPORT_MASTER_KEY")
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise RuntimeError(f"missing server configuration: {', '.join(missing)}")
        return cls(
            database_path=os.getenv("SUPPORT_CONTROL_DB", "support-control.db"),
            admin_token=required["SUPPORT_ADMIN_TOKEN"],
            bootstrap_token=required["SUPPORT_BOOTSTRAP_TOKEN"],
            master_key=required["SUPPORT_MASTER_KEY"],
            allow_http=os.getenv("SUPPORT_ALLOW_HTTP") == "1",
        )


def create_app(settings: ServerSettings | None = None) -> FastAPI:
    settings = settings or ServerSettings.from_environment()
    store = ControlStore(settings.database_path, settings.master_key)
    app = FastAPI(title="Support-Agent Control Server", version="0.6.0")

    @app.middleware("http")
    async def transport_security(request: Request, call_next):
        forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        local = request.client and request.client.host in {"127.0.0.1", "::1", "testclient"}
        if not settings.allow_http and forwarded_proto != "https" and not local:
            return Response("HTTPS is required", status_code=400)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def require_admin(authorization: Annotated[str | None, Header()] = None) -> None:
        prefix = "Bearer "
        if not authorization or not authorization.startswith(prefix):
            raise HTTPException(401, "admin authorization required")
        if not hmac.compare_digest(authorization[len(prefix):], settings.admin_token):
            raise HTTPException(403, "invalid admin token")

    def require_bootstrap(x_bootstrap_token: Annotated[str | None, Header()] = None) -> None:
        if not x_bootstrap_token or not hmac.compare_digest(x_bootstrap_token, settings.bootstrap_token):
            raise HTTPException(403, "invalid bootstrap token")

    async def require_device(request: Request, device_id: str) -> None:
        timestamp = request.headers.get("x-timestamp")
        nonce = request.headers.get("x-nonce")
        signature = request.headers.get("x-signature")
        if request.headers.get("x-device-id") != device_id or not timestamp or not nonce or not signature:
            raise HTTPException(401, "signed device request required")
        secret = store.get_device_secret(device_id)
        if secret is None:
            raise HTTPException(403, "unknown or revoked device")
        body = await request.body()
        if not verify_request_signature(secret, request.method, request.url.path, timestamp, nonce, body, signature):
            raise HTTPException(403, "invalid or expired request signature")
        if not store.consume_nonce(device_id, nonce):
            raise HTTPException(409, "request nonce was already used")
        store.touch_device(device_id)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.6.0"}

    @app.post("/v1/devices/register", response_model=DeviceCredentialResponse)
    def register_device(payload: RegisterDeviceRequest, _: None = Depends(require_bootstrap)) -> DeviceCredentialResponse:
        try:
            secret, version = store.register_device(payload.device_id, payload.display_name)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return DeviceCredentialResponse(device_id=payload.device_id, device_secret=secret, secret_version=version)

    @app.get("/v1/admin/devices", response_model=list[DeviceView])
    def list_devices(_: None = Depends(require_admin)) -> list[DeviceView]:
        return store.list_devices()

    @app.post("/v1/admin/devices/{device_id}/rotate", response_model=DeviceCredentialResponse)
    def rotate_device(device_id: str, _: None = Depends(require_admin)) -> DeviceCredentialResponse:
        try:
            secret, version = store.rotate_device_secret(device_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return DeviceCredentialResponse(device_id=device_id, device_secret=secret, secret_version=version)

    @app.post("/v1/admin/devices/{device_id}/revoke", status_code=204)
    def revoke_device(device_id: str, _: None = Depends(require_admin)) -> Response:
        try:
            store.set_revoked(device_id, True)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return Response(status_code=204)

    @app.post("/v1/admin/devices/{device_id}/activate", status_code=204)
    def activate_device(device_id: str, _: None = Depends(require_admin)) -> Response:
        try:
            store.set_revoked(device_id, False)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return Response(status_code=204)

    @app.post("/v1/admin/tasks", response_model=TaskView)
    def create_task(payload: CreateTaskRequest, _: None = Depends(require_admin)) -> TaskView:
        try:
            parameters = validate_task_parameters(payload.action, payload.parameters)
            policy = ACTION_POLICIES[payload.action]
            return store.create_task(
                payload.device_id,
                payload.action,
                parameters,
                policy.requires_consent,
                payload.ttl_seconds,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/v1/admin/tasks", response_model=list[TaskView])
    def list_tasks(_: None = Depends(require_admin), device_id: str | None = None, limit: int = 100) -> list[TaskView]:
        return store.list_tasks(device_id=device_id, limit=min(max(limit, 1), 500))

    @app.get("/v1/admin/tasks/{task_id}", response_model=TaskView)
    def get_task(task_id: str, _: None = Depends(require_admin)) -> TaskView:
        try:
            return store.get_task(task_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/v1/devices/{device_id}/tasks/next", response_model=SignedTask)
    async def next_task(device_id: str, request: Request) -> SignedTask | Response:
        await require_device(request, device_id)
        try:
            task = store.claim_next_task(device_id)
        except ValueError as exc:
            raise HTTPException(403, str(exc)) from exc
        if task is None:
            return Response(status_code=204)
        secret = store.get_device_secret(device_id)
        assert secret is not None
        payload = {
            "task_id": task.task_id,
            "device_id": task.device_id,
            "action": task.action.value,
            "parameters": task.parameters,
            "requires_consent": task.requires_consent,
            "created_at": task.created_at.isoformat(),
            "expires_at": task.expires_at.isoformat(),
        }
        return SignedTask(**payload, signature=sign_payload(secret, payload))

    @app.post("/v1/devices/{device_id}/tasks/{task_id}/results", status_code=204)
    async def submit_result(
        device_id: str,
        task_id: str,
        submission: TaskResultSubmission,
        request: Request,
    ) -> Response:
        await require_device(request, device_id)
        try:
            store.save_result(task_id, device_id, submission)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(status_code=204)

    @app.post("/v1/devices/{device_id}/tickets", response_model=TicketView, status_code=201)
    async def create_ticket(
        device_id: str,
        payload: CreateTicketRequest,
        request: Request,
    ) -> TicketView:
        await require_device(request, device_id)
        try:
            ticket = store.create_ticket(device_id, payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        forwarded, error = forward_ticket_email(ticket)
        return store.record_ticket_forwarding(ticket.ticket_id, forwarded=forwarded, error=error)

    @app.get("/v1/admin/tickets", response_model=list[TicketView])
    def list_tickets(
        _: None = Depends(require_admin),
        device_id: str | None = None,
        status: TicketStatus | None = None,
        limit: int = 100,
    ) -> list[TicketView]:
        return store.list_tickets(device_id=device_id, status=status, limit=min(max(limit, 1), 500))

    @app.get("/v1/admin/tickets/{ticket_id}", response_model=TicketView)
    def get_ticket(ticket_id: str, _: None = Depends(require_admin)) -> TicketView:
        try:
            return store.get_ticket(ticket_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/v1/admin/tickets/{ticket_id}/status/{ticket_status}", response_model=TicketView)
    def update_ticket_status(
        ticket_id: str,
        ticket_status: TicketStatus,
        _: None = Depends(require_admin),
    ) -> TicketView:
        try:
            return store.set_ticket_status(ticket_id, ticket_status)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/v1/admin/tickets/{ticket_id}/forward", response_model=TicketView)
    def forward_ticket(ticket_id: str, _: None = Depends(require_admin)) -> TicketView:
        try:
            ticket = store.get_ticket(ticket_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        forwarded, error = forward_ticket_email(ticket)
        return store.record_ticket_forwarding(ticket_id, forwarded=forwarded, error=error)

    return app
