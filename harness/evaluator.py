"""Deterministic trace evaluator for Agent regression tests."""
from __future__ import annotations

from typing import Any, Mapping

from agent.handoff_protocol import validate_handoff
from .policy import validate_public_result


def evaluate_trace(trace: Mapping[str, Any]) -> dict[str, Any]:
    handoffs = trace.get("handoff_events") or []
    handoff_results = [validate_handoff(item) for item in handoffs if isinstance(item, Mapping)]
    private_result = validate_public_result(trace)
    stages = trace.get("roles") if isinstance(trace.get("roles"), Mapping) else {}
    stage_names = [name for name in ("planner", "executor", "diagnoser", "verifier") if name in stages]
    checks = {
        "has_run_id": bool(trace.get("run_id")),
        "role_progress": stage_names == ["planner", "executor", "diagnoser", "verifier"],
        "handoffs_valid": all(item.get("valid") for item in handoff_results) if handoff_results else False,
        "public_only": private_result["valid"],
    }
    return {
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "handoff_count": len(handoff_results),
        "failure_reasons": [key for key, passed in checks.items() if not passed],
    }
