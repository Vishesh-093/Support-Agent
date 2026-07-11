import subprocess
from unittest.mock import patch

import pytest

from support_agent.diagnosis import diagnose_network
from support_agent.diagnostics import ping_host
from support_agent.models import DiagnosisCode, DiagnosticResult, DiagnosticStatus
from support_agent.validation import validate_host


def result(test: str, status: DiagnosticStatus) -> DiagnosticResult:
    return DiagnosticResult(test=test, status=status, duration_ms=1, evidence=f"{test} {status.value}")


def test_validate_host_normalizes_hostname() -> None:
    assert validate_host("Example.COM") == "example.com"


def test_validate_host_accepts_ip() -> None:
    assert validate_host("1.1.1.1") == "1.1.1.1"


@pytest.mark.parametrize("value", ["example.com;whoami", "https://example.com", " example.com", "example.com/path"])
def test_validate_host_rejects_unsafe_targets(value: str) -> None:
    with pytest.raises(ValueError):
        validate_host(value)


def test_dns_failure_with_working_internet_is_likely_dns_issue() -> None:
    diagnosis = diagnose_network(
        result("gateway_ping", DiagnosticStatus.PASSED),
        result("internet_ping", DiagnosticStatus.PASSED),
        result("dns", DiagnosticStatus.FAILED),
    )
    assert diagnosis.code == DiagnosisCode.LIKELY_DNS_ISSUE


def test_failed_gateway_is_local_network_issue() -> None:
    diagnosis = diagnose_network(
        result("gateway_ping", DiagnosticStatus.FAILED),
        result("internet_ping", DiagnosticStatus.FAILED),
        result("dns", DiagnosticStatus.FAILED),
    )
    assert diagnosis.code == DiagnosisCode.LOCAL_NETWORK_ISSUE


def test_missing_gateway_and_failed_internet_is_insufficient_evidence() -> None:
    diagnosis = diagnose_network(
        None,
        result("internet_ping", DiagnosticStatus.FAILED),
        result("dns", DiagnosticStatus.FAILED),
    )
    assert diagnosis.code == DiagnosisCode.INSUFFICIENT_EVIDENCE


def test_ping_success_returns_structured_evidence() -> None:
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout="64 bytes from 1.1.1.1: time=12.4 ms\n0% packet loss",
        stderr="",
    )
    with patch("support_agent.diagnostics.subprocess.run", return_value=completed):
        ping = ping_host("1.1.1.1")

    assert ping.status == DiagnosticStatus.PASSED
    assert ping.metadata["latency_ms"] == 12.4
    assert ping.metadata["packet_loss_percent"] == 0.0


def test_ping_failure_does_not_claim_success() -> None:
    completed = subprocess.CompletedProcess(args=["ping"], returncode=1, stdout="100% packet loss", stderr="")
    with patch("support_agent.diagnostics.subprocess.run", return_value=completed):
        ping = ping_host("1.1.1.1")

    assert ping.status == DiagnosticStatus.FAILED
    assert ping.error is not None
