from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class DiagnosticStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    UNKNOWN = "unknown"


class DiagnosisCode(StrEnum):
    LOCAL_NETWORK_ISSUE = "local_network_issue"
    INTERNET_OR_ROUTING_ISSUE = "internet_or_routing_issue"
    LIKELY_DNS_ISSUE = "likely_dns_issue"
    NO_NETWORK_FAULT_DETECTED = "no_network_fault_detected"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class DiagnosticResult(BaseModel):
    test: str
    status: DiagnosticStatus
    target: str | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    duration_ms: float = Field(ge=0)
    error: str | None = None
    evidence: str
    return_code: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Diagnosis(BaseModel):
    code: DiagnosisCode
    confidence: float = Field(ge=0, le=1)
    facts: list[str]
    uncertainty: list[str] = Field(default_factory=list)
    recommended_action: str


class SupportReport(BaseModel):
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    diagnostics: list[DiagnosticResult]
    diagnosis: Diagnosis
