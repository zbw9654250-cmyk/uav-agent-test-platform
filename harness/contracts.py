"""Task and execution contracts used by the Agent harness."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    scenario_id: str
    allowed_roles: tuple[str, ...] = ("planner", "executor", "diagnoser", "verifier", "repairer")
    allowed_tools: tuple[str, ...] = (
        "validate_test_plan",
        "run_ground_test",
        "get_public_observations",
        "diagnose_simulated_fault",
        "retrieve_public_knowledge",
        "repair_workflow_failure",
        "verify_workflow_recovery",
    )
    max_repair_attempts: int = 2
    max_tool_calls: int = 24
    require_public_only: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "scenario_id": self.scenario_id,
            "allowed_roles": list(self.allowed_roles),
            "allowed_tools": list(self.allowed_tools),
            "max_repair_attempts": self.max_repair_attempts,
            "max_tool_calls": self.max_tool_calls,
            "require_public_only": self.require_public_only,
        }


@dataclass
class HarnessState:
    task: TaskSpec
    run_id: str
    status: str = "created"
    tool_calls: int = 0
    handoff_ids: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)

    def record_tool_call(self, name: str) -> None:
        if name not in self.task.allowed_tools:
            raise ValueError(f"tool_not_allowed:{name}")
        self.tool_calls += 1
        if self.tool_calls > self.task.max_tool_calls:
            raise RuntimeError("tool_budget_exhausted")

    def record_event(self, event: Mapping[str, Any]) -> None:
        self.events.append(dict(event))
