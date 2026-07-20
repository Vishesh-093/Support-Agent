from __future__ import annotations

from .diagnosis import diagnose_network
from .diagnostics import detect_default_gateway, ping_host, resolve_dns
from .models import DiagnosticStatus, SupportReport


class SupportAgent:
    def run(self, domain: str = "example.com", internet_target: str = "1.1.1.1") -> SupportReport:
        gateway_detection = detect_default_gateway()
        diagnostics = [gateway_detection]
        gateway_ping = None

        if gateway_detection.status == DiagnosticStatus.PASSED and gateway_detection.target:
            gateway_ping = ping_host(gateway_detection.target)
            diagnostics.append(gateway_ping)

        internet_ping = ping_host(internet_target)
        dns_result = resolve_dns(domain)
        diagnostics.extend([internet_ping, dns_result])

        diagnosis = diagnose_network(gateway_ping, internet_ping, dns_result)
        return SupportReport(diagnostics=diagnostics, diagnosis=diagnosis)
