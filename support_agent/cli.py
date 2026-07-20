from __future__ import annotations

import argparse

from .advisor import AdvisorSettings, advise
from .agent import SupportAgent
from .guides import build_teaching_plan, format_teaching_plan
from .models import DiagnosisCode
from .reporting import save_incident


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local diagnostics and verified self-service coaching.")
    parser.add_argument("--domain", default="example.com")
    parser.add_argument("--internet-target", default="1.1.1.1")
    parser.add_argument("--os-name")
    parser.add_argument("--os-version")
    parser.add_argument("--advisor", choices=["deterministic", "ollama", "openai_compatible"])
    args = parser.parse_args()
    if bool(args.os_name) != bool(args.os_version):
        parser.error("--os-name and --os-version must be supplied together")

    report = SupportAgent().run(args.domain, args.internet_target)
    plan = build_teaching_plan(report.diagnosis.code, os_name=args.os_name, os_version=args.os_version)
    settings = AdvisorSettings.from_environment()
    if args.advisor:
        settings = AdvisorSettings(provider=args.advisor, base_url=settings.base_url, model=settings.model, api_key=settings.api_key)
    print(advise(report, plan, settings))
    print(format_teaching_plan(plan))
    if report.diagnosis.code != DiagnosisCode.NO_NETWORK_FAULT_DETECTED:
        print(f"\nIncident saved: {save_incident(report)}")
    if report.diagnosis.code == DiagnosisCode.NO_NETWORK_FAULT_DETECTED:
        return 0
    return 1 if plan.status == "available" else 2


if __name__ == "__main__":
    raise SystemExit(main())
