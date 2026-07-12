from __future__ import annotations

import hmac
import os
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from pydantic import BaseModel

from .models import CreateTaskRequest, RegisterDeviceRequest, RegisterDeviceResponse, SignedTask, TaskResultSubmission, TaskView
from .policy import ACTION_POLICIES, validate_task_parameters
from .security import sign_payload, verify_request_signature
from .store import ControlStore


class ServerSettings(BaseModel):
    database_path: str = "support-control.db"
    admin_token: str
    bootstrap_token: str
    allow_http: bool = False

    @classmethod
    def from_environment(cls) -> "ServerSettings":
        admin_token = os.getenv("SUPPORT_ADMIN_TOKEN")
        bootstrap_token = os.getenv("SUPPORT_BOOTSTRAP_TOKEN")
        if not admin_token or not bootstrap_token:
            raise RuntimeError("SUPPORT_ADMIN_TOKEN and SUPPORT_BOOTSTRAP_TOKEN are required")
        return cls(
            database_path=os.getenv("SUPPORT_CONTROL_DB", "support-control.db"),
            admin_token=admin_token,
            bootstrap_token=bootstrap_token,
            allow_http=os.getenv("SUPPORT_ALLOW_HTTP") == "1",
        )


def create_app(settings: ServerSettings | None = None) -> FastAPI:
    settings = settings or ServerSettings.from_environment()
    store = ControlStore(settings.database_path)
    app = FastAPI(title="Support-Agent Control Server", version="0.3.0")

    @app.middleware("http")
    async def enforce_transport_security(request: Request, call_next):
        forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        local_client = request.client and request.client.host in {"127.0.0.1", "::1", "testclient"}
        if not settings.allow_http and forwarded_proto != "https" and not local_client:
            return Response("HTTPS is required", status_code=status.HTTP_400_BAD_REQUEST)
        return await call_next(request)

    def require_admin(authorization: Annotated[str | None, Header()] = None) -> None:
        prefix = "Bearer "
        if not authorization or not authorization.startswith(prefix):
            raise HTTPException(status_code=401, detail="admin authorization required")
        if not hmac.compare_digest(authorization[len(prefix):], settings.admin_token):
            raise HTTPException(status_code=403, detail="invalid admin token")

    def require_bootstrap(x_bootstrap_token: Annotated[str | None, Header()] = None) -> None:
        if not x_bootstrap_token or not hmac.compare_digest(x_bootstrap_token, settings.bootstrap_token):
            raise HTTPException(status_code=403, detail="invalid bootstrap token")

    async def require_device(request: Request, device_id: str) -> None:
        timestamp = request.headers.get("x-timestamp")
        nonce = request.headers.get("x-request-nonce")
        signature = request.headers.get("x-signature")
        if (
            request.headers.get("x-device-id") != device_id
            or not timestamp
            or not nonce
            or not signature
        ):
            raise HTTPException(status_code=401, detail="signed device request required")
        secret = store.get_device_secret(device_id)
        if secret is None:
            raise HTTPException(status_code=404, detail="unknown device")
        body = await request.body()
        if not verify_request_signature(
            secret,
            request.method,
            request.url.path,
            timestamp,
            nonce,
            body,
            signature,
        ):
            raise HTTPException(
                status_code=403,
                detail="invalid or expired request signature",
            )
        if not store.consume_request_nonce(device_id, nonce):
            raise HTTPException(
                status_code=403,
                detail="request signature has already been used",
            )
        store.touch_device(device_id)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/v1/devices/register",
        response_model=RegisterDeviceResponse,
        dependencies=[Depends(require_bootstrap)],
    )
    def register_device(payload: RegisterDeviceRequest) -> RegisterDeviceResponse:
        try:
            secret = store.register_device(payload.device_id, payload.display_name)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return RegisterDeviceResponse(device_id=payload.device_id, device_secret=secret)

    @app.post(
        "/v1/admin/tasks",
        response_model=TaskView,
        dependencies=[Depends(require_admin)],
    )
    def create_task(payload: CreateTaskRequest) -> TaskView:
        try:
            parameters = validate_task_parameters(payload.action, payload.parameters)
            policy = ACTION_POLICIES[payload.action]
            return store.create_task(payload.device_id, payload.action, parameters, policy.requires_consent, payload.ttl_seconds)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get(
        "/v1/admin/tasks/{task_id}",
        response_model=TaskView,
        dependencies=[Depends(require_admin)],
    )
    def get_task(task_id: str) -> TaskView:
        try:
            return store.get_task(task_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/v1/devices/{device_id}/tasks/next", response_model=SignedTask)
    async def next_task(device_id: str, request: Request) -> SignedTask | Response:
        await require_device(request, device_id)
        task = store.claim_next_task(device_id)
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
    async def submit_result(device_id: str, task_id: str, submission: TaskResultSubmission, request: Request) -> Response:
        await require_device(request, device_id)
        try:
            store.save_result(task_id, device_id, submission)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return Response(status_code=204)

    return app
