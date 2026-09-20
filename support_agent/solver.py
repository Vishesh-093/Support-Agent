from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .agent import SupportAgent
from .control.endpoint import execute_allowlisted_action
from .control.models import ActionId, TaskStatus
from .guides import build_teaching_plan
from .models import DiagnosisCode, SupportReport


class SolveOutcome(BaseModel):
    status: Literal["resolved", "needs_consent", "escalate", "failed"]
    user_request: str
    report: SupportReport | None = None
    recommended_action: ActionId | None = None
    parameters: dict = Field(default_factory=dict)
    stop_reason: str | None = None
    user_message: str
    attempted_actions: list[dict] = Field(default_factory=list)
    error_log: list[str] = Field(default_factory=list)


def analyze_support_request(user_request: str) -> SolveOutcome:
    request_text = user_request.strip()
    if not request_text:
        return SolveOutcome(
            status="failed",
            user_request="",
            stop_reason="The request was empty.",
            user_message="Describe what is not working, then try again.",
        )

    try:
        report = SupportAgent().run()
    except Exception as exc:
        error = f"Diagnostic engine failed: {type(exc).__name__}: {exc}"
        return SolveOutcome(
            status="escalate",
            user_request=request_text,
            stop_reason="Support-Agent could not complete its approved diagnostic set.",
            user_message="I could not safely finish the diagnosis. I will prepare a ticket with the error instead of guessing.",
            error_log=[error],
        )

    code = report.diagnosis.code
    if code == DiagnosisCode.NO_NETWORK_FAULT_DETECTED:
        return SolveOutcome(
            status="escalate",
            user_request=request_text,
            report=report,
            stop_reason=(
                "The approved network checks passed, but Support-Agent did not reproduce or verify the user's reported problem. "
                "No repair is justified by the current evidence."
            ),
            user_message=(
                "The network checks passed, but that does not prove your reported problem is solved. "
                "I will create a ticket with the healthy network evidence so IT does not repeat the same checks."
            ),
        )

    if code == DiagnosisCode.LIKELY_DNS_ISSUE:
        plan = build_teaching_plan(code)
        if plan.status == "available" and plan.guide is not None:
            return SolveOutcome(
                status="needs_consent",
                user_request=request_text,
                report=report,
                recommended_action=ActionId.FLUSH_DNS,
                parameters={"domain": "example.com"},
                user_message=(
                    "I found evidence consistent with a DNS problem and a verified low-risk repair. "
                    "Clearing the DNS cache requires your approval; I will retest DNS immediately afterward."
                ),
            )
        return SolveOutcome(
            status="escalate",
            user_request=request_text,
            report=report,
            stop_reason=plan.reason,
            user_message=(
                "I found a likely DNS problem, but I do not have a verified repair for this operating-system version. "
                "I will create a ticket instead of inventing steps."
            ),
        )

    reason = (
        f"Diagnosis '{code.value}' has no approved automatic repair mapping in this release. "
        "A broader or privileged change would exceed the endpoint policy."
    )
    return SolveOutcome(
        status="escalate",
        user_request=request_text,
        report=report,
        stop_reason=reason,
        user_message="I cannot safely continue automatically. I will send IT the evidence and the exact reason I stopped.",
    )


def apply_recommended_fix(outcome: SolveOutcome) -> SolveOutcome:
    if outcome.status != "needs_consent" or outcome.recommended_action is None:
        return outcome

    result = execute_allowlisted_action(outcome.recommended_action, outcome.parameters)
    attempted = [
        *outcome.attempted_actions,
        {
            "action": outcome.recommended_action.value,
            "status": result.status.value,
            "verified_fixed": bool(result.output.get("verified_fixed")),
            "error": result.error,
        },
    ]
    if result.status == TaskStatus.COMPLETED and result.output.get("verified_fixed") is True:
        return outcome.model_copy(
            update={
                "status": "resolved",
                "attempted_actions": attempted,
                "stop_reason": None,
                "user_message": "The approved repair completed and the follow-up diagnostic verified that the DNS issue is fixed.",
                "error_log": [],
            }
        )

    error = result.error or "The approved repair did not pass verification."
    return outcome.model_copy(
        update={
            "status": "escalate",
            "attempted_actions": attempted,
            "stop_reason": "The approved repair was attempted but the required verification did not pass.",
            "user_message": "I tried the approved fix, but I could not verify that it solved the problem. I will create a ticket with the before/after evidence.",
            "error_log": [error],
        }
    )
