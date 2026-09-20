from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ActionId(StrEnum):
    NETWORK_SNAPSHOT = "network_snapshot"
    PING_HOST = "ping_host"
    DNS_LOOKUP = "dns_lookup"
    FLUSH_DNS = "flush_dns"


class TaskStatus(StrEnum):
    QUEUED = "queued"
    DELIVERED = "delivered"
    COMPLETED = "completed"
    FAILED = "failed"
    CONSENT_REQUIRED = "consent_required"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class TicketStatus(StrEnum):
    OPEN = "open"
    FORWARDED = "forwarded"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    CLOSED = "closed"


class TicketSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RegisterDeviceRequest(BaseModel):
    device_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")
    display_name: str = Field(min_length=1, max_length=120)


class DeviceCredentialResponse(BaseModel):
    device_id: str
    device_secret: str
    secret_version: int
    warning: str = "Store this secret securely. It is shown only now."


class DeviceView(BaseModel):
    device_id: str
    display_name: str
    secret_version: int
    revoked: bool
    created_at: datetime
    last_seen_at: datetime | None = None


class CreateTaskRequest(BaseModel):
    device_id: str
    action: ActionId
    parameters: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = Field(default=300, ge=30, le=3600)


class SignedTask(BaseModel):
    task_id: str
    device_id: str
    action: ActionId
    parameters: dict[str, Any]
    requires_consent: bool
    created_at: datetime
    expires_at: datetime
    signature: str


class TaskResultSubmission(BaseModel):
    status: TaskStatus
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = Field(default=None, max_length=2000)
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TaskView(BaseModel):
    task_id: str
    device_id: str
    action: ActionId
    parameters: dict[str, Any]
    requires_consent: bool
    status: TaskStatus
    created_at: datetime
    expires_at: datetime
    delivered_at: datetime | None = None
    result: TaskResultSubmission | None = None


class CreateTicketRequest(BaseModel):
    user_request: str = Field(min_length=1, max_length=2000)
    severity: TicketSeverity = TicketSeverity.MEDIUM
    stop_reason: str = Field(min_length=1, max_length=2000)
    user_message: str = Field(min_length=1, max_length=4000)
    it_summary: str = Field(min_length=1, max_length=8000)
    diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    attempted_actions: list[dict[str, Any]] = Field(default_factory=list)
    error_log: list[str] = Field(default_factory=list, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TicketView(BaseModel):
    ticket_id: str
    device_id: str
    user_request: str
    severity: TicketSeverity
    status: TicketStatus
    stop_reason: str
    user_message: str
    it_summary: str
    diagnostics: list[dict[str, Any]]
    attempted_actions: list[dict[str, Any]]
    error_log: list[str]
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    forwarded_at: datetime | None = None
    forward_error: str | None = None
