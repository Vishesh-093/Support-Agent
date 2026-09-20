from __future__ import annotations

from unittest.mock import patch

from support_agent.models import Diagnosis, DiagnosisCode, DiagnosticResult, DiagnosticStatus, SupportReport
from support_agent.solver import analyze_support_request


def healthy_network_report() -> SupportReport:
    return SupportReport(
        diagnostics=[
            DiagnosticResult(
                test="ping",
                status=DiagnosticStatus.PASSED,
                target="1.1.1.1",
                duration_ms=1,
                evidence="Ping succeeded.",
            )
        ],
        diagnosis=Diagnosis(
            code=DiagnosisCode.NO_NETWORK_FAULT_DETECTED,
            confidence=0.75,
            facts=["Internet ping passed."],
            uncertainty=["The reported application problem was not reproduced."],
            recommended_action="Test the affected application.",
        ),
    )


def test_healthy_network_does_not_claim_user_issue_is_resolved() -> None:
    with patch("support_agent.solver.SupportAgent.run", return_value=healthy_network_report()):
        outcome = analyze_support_request("My printer is not working")
    assert outcome.status == "escalate"
    assert "does not prove" in outcome.user_message
    assert "did not reproduce" in outcome.stop_reason
