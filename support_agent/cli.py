from __future__ import annotations

import argparse

from .agent import SupportAgent
from .models import DiagnosisCode
from .notification import notify_it
from .reporting import format_report, save_incident


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run safe local network diagnostics.")
    parser.add_argument("--domain", default="example.com", help="Domain used for the DNS test")
    parser.add_argument("--internet-target", default="1.1.1.1", help="IP or hostname used for the internet ping")
    parser.add_argument("--notify-it", action="store_true", help="Email IT when a fault or uncertainty is detected")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    report = SupportAgent().run(domain=args.domain, internet_target=args.internet_target)
    report_text = format_report(report)
    print(report_text)

    needs_escalation = report.diagnosis.code != DiagnosisCode.NO_NETWORK_FAULT_DETECTED
    if needs_escalation:
        incident_path = save_incident(report)
        print(f"\nIncident saved: {incident_path}")
        if args.notify_it:
            notify_it(report_text)
            print("IT notification sent.")

    return 0 if report.diagnosis.code == DiagnosisCode.NO_NETWORK_FAULT_DETECTED else 2


if __name__ == "__main__":
    raise SystemExit(main())
