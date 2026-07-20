from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from support_agent.validation import validate_host

from .models import ActionId


@dataclass(frozen=True)
class ActionPolicy:
    read_only: bool
    requires_consent: bool
    description: str


ACTION_POLICIES: dict[ActionId, ActionPolicy] = {
    ActionId.NETWORK_SNAPSHOT: ActionPolicy(True, False, "Run approved network diagnostics."),
    ActionId.PING_HOST: ActionPolicy(True, False, "Ping one validated target."),
    ActionId.DNS_LOOKUP: ActionPolicy(True, False, "Resolve one validated domain."),
    ActionId.FLUSH_DNS: ActionPolicy(False, True, "Clear the local DNS cache and verify DNS again."),
}


def validate_task_parameters(action: ActionId, parameters: dict[str, Any]) -> dict[str, Any]:
    if action == ActionId.NETWORK_SNAPSHOT:
        allowed = {"domain", "internet_target"}
        _reject_extra(parameters, allowed)
        return {
            "domain": validate_host(str(parameters.get("domain", "example.com"))),
            "internet_target": validate_host(str(parameters.get("internet_target", "1.1.1.1"))),
        }
    if action == ActionId.PING_HOST:
        _require_exact(parameters, {"target"})
        return {"target": validate_host(str(parameters["target"]))}
    if action == ActionId.DNS_LOOKUP:
        _require_exact(parameters, {"domain"})
        return {"domain": validate_host(str(parameters["domain"]))}
    if action == ActionId.FLUSH_DNS:
        allowed = {"domain"}
        _reject_extra(parameters, allowed)
        return {"domain": validate_host(str(parameters.get("domain", "example.com")))}
    raise ValueError(f"unsupported action: {action}")


def _reject_extra(parameters: dict[str, Any], allowed: set[str]) -> None:
    extra = set(parameters) - allowed
    if extra:
        raise ValueError(f"unexpected parameter(s): {', '.join(sorted(extra))}")


def _require_exact(parameters: dict[str, Any], required: set[str]) -> None:
    _reject_extra(parameters, required)
    missing = required - set(parameters)
    if missing:
        raise ValueError(f"missing parameter(s): {', '.join(sorted(missing))}")
