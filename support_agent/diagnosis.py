from __future__ import annotations

from .models import Diagnosis, DiagnosisCode, DiagnosticResult, DiagnosticStatus


def diagnose_network(
    gateway_ping: DiagnosticResult | None,
    internet_ping: DiagnosticResult,
    dns_result: DiagnosticResult,
) -> Diagnosis:
    facts = [internet_ping.evidence, dns_result.evidence]
    uncertainty: list[str] = []

    if gateway_ping is not None:
        facts.insert(0, gateway_ping.evidence)
    else:
        uncertainty.append("The default gateway could not be tested.")

    if internet_ping.status == DiagnosticStatus.PASSED and dns_result.status == DiagnosticStatus.FAILED:
        return Diagnosis(
            code=DiagnosisCode.LIKELY_DNS_ISSUE,
            confidence=0.9,
            facts=facts,
            uncertainty=uncertainty,
            recommended_action="Use the incident report to ask IT to check the configured DNS resolver and network policy.",
        )

    if gateway_ping is not None and gateway_ping.status == DiagnosticStatus.FAILED:
        return Diagnosis(
            code=DiagnosisCode.LOCAL_NETWORK_ISSUE,
            confidence=0.85,
            facts=facts,
            uncertainty=uncertainty,
            recommended_action="Check Wi-Fi, Ethernet, adapter state, and the local router or access point; contact IT if unavailable.",
        )

    if (
        gateway_ping is not None
        and gateway_ping.status == DiagnosticStatus.PASSED
        and internet_ping.status == DiagnosticStatus.FAILED
    ):
        return Diagnosis(
            code=DiagnosisCode.INTERNET_OR_ROUTING_ISSUE,
            confidence=0.8,
            facts=facts,
            uncertainty=uncertainty,
            recommended_action="Contact IT to investigate routing, firewall, ISP, or upstream connectivity.",
        )

    if internet_ping.status == DiagnosticStatus.PASSED and dns_result.status == DiagnosticStatus.PASSED:
        return Diagnosis(
            code=DiagnosisCode.NO_NETWORK_FAULT_DETECTED,
            confidence=0.75,
            facts=facts,
            uncertainty=uncertainty + ["A specific application, proxy, or website may still be failing."],
            recommended_action="Test the affected application and provide its name and error to IT if the problem continues.",
        )

    return Diagnosis(
        code=DiagnosisCode.INSUFFICIENT_EVIDENCE,
        confidence=0.25,
        facts=facts,
        uncertainty=uncertainty + ["The available tests do not prove one root cause."],
        recommended_action="Contact IT with the generated evidence instead of attempting an unverified repair.",
    )
