from __future__ import annotations

import argparse

from .agent import SupportAgent
from .guides import build_teaching_plan, format_teaching_plan
from .models import DiagnosisCode
from .notification import notify_it
from .reporting import format_report, save_incident


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run safe local network diagnostics and verified self-service coaching.")
    parser.add_argument("--domain", default="example.com", help="Domain used for the DNS test")
    parser.add_argument("--internet-target", default="1.1.1.1", help="IP or hostname used for the internet ping")
    parser.add_argument("--notify-it", action="store_true", help="Email IT when a fault or uncertainty is detected")
    parser.add_argument("--no-guide", action="store_true", help="Do not print the local verified repair guide")
    parser.add_argument("--os-name", help="Override detected OS for guide testing, for example windows")
    parser.add_argument("--os-version", help="Override detected OS version for guide testing, for example 11")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if bool(args.os_name) != bool(args.os_version):
        raise SystemExit("--os-name and --os-version must be supplied together")

    report = SupportAgent().run(domain=args.domain, internet_target=args.internet_target)
    report_text = format_report(report)
    print(report_text)

    plan = build_teaching_plan(
        report.diagnosis.code,
        os_name=args.os_name,
        os_version=args.os_version,
    )
    if not args.no_guide:
        print(format_teaching_plan(plan))

    needs_escalation = (
        report.diagnosis.code != DiagnosisCode.NO_NETWORK_FAULT_DETECTED
        and plan.status != "available"
    )
    unresolved = report.diagnosis.code != DiagnosisCode.NO_NETWORK_FAULT_DETECTED

    if unresolved:
        incident_path = save_incident(report)
        print(f"\nIncident saved: {incident_path}")

    if needs_escalation and args.notify_it:
        notify_it(report_text)
        print("IT notification sent.")

    if report.diagnosis.code == DiagnosisCode.NO_NETWORK_FAULT_DETECTED:
        return 0
    if plan.status == "available":
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
