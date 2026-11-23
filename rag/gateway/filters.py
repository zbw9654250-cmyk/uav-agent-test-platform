from __future__ import annotations

from typing import Any

ROLE_POLICY = {
    "planner": {"sensitivities": {"public"}, "kinds": {"test_procedure", "workflow", "tool_contract"}},
    "executor": {"sensitivities": set(), "kinds": set()},
    "diagnoser": {"sensitivities": {"public"}, "kinds": {"observation_schema", "metric_definition", "diagnostic_limit", "diagnostic_criteria", "tool_contract", "workflow"}},
    "verifier": {"sensitivities": {"public"}, "kinds": {"output_schema", "observation_schema", "metric_definition", "diagnostic_criteria", "privacy_policy", "tool_contract", "workflow"}},
    "repairer": {"sensitivities": {"public"}, "kinds": {"workflow", "tool_contract", "observation_schema", "metric_definition", "diagnostic_limit", "diagnostic_criteria"}},
    "evaluator": {"sensitivities": {"public", "evaluator_only"}, "kinds": set()},
}


def allowed(role: str, chunk: dict[str, Any]) -> bool:
    policy = ROLE_POLICY.get(role)
    if not policy:
        return False
    if chunk.get("sensitivity") not in policy["sensitivities"]:
        return False
    roles = set(chunk.get("allowed_roles", []))
    if role not in roles and role != "evaluator":
        return False
    kinds = policy["kinds"]
    return not kinds or chunk.get("kind") in kinds
