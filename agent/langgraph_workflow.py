"""LangGraph orchestration for the public UAV test workflow.

The graph is deliberately transport- and model-agnostic.  Production adapters
can replace the node functions with the existing Planner, Executor, Diagnoser,
Verifier and Repairer implementations without changing the state contract.
"""
from __future__ import annotations

from typing import Any, Callable, Literal, TypedDict

try:
    from langgraph.graph import END, START, StateGraph
except ImportError as exc:  # pragma: no cover - exercised only without optional dependency
    raise RuntimeError(
        "LangGraph is required for this workflow. Install requirements.txt first."
    ) from exc


class WorkflowState(TypedDict, total=False):
    run_id: str
    status: str
    repair_attempts: int
    repair_action: str
    handoffs: list[dict[str, Any]]
    public_evidence: list[dict[str, Any]]
    error: dict[str, Any]


Node = Callable[[WorkflowState], dict[str, Any]]


def _default_node(role: str, next_status: str) -> Node:
    def node(state: WorkflowState) -> dict[str, Any]:
        return {
            "status": next_status,
            "handoffs": list(state.get("handoffs", [])) + [{
                "from_role": role,
                "status": "ready",
                "run_id": state.get("run_id", "local"),
            }],
        }

    return node


def _route_after_verifier(state: WorkflowState) -> Literal["repairer", "__end__"]:
    return END if state.get("status") == "passed" else "repairer"


def _route_after_repairer(state: WorkflowState) -> Literal[
    "planner", "executor", "diagnoser", "__end__"
]:
    action = state.get("repair_action", "stop")
    if action in {"replan", "retry_plan"}:
        return "planner"
    if action in {"retry_execution", "retry_tool"}:
        return "executor"
    if action in {"recheck_evidence", "retry_diagnosis"}:
        return "diagnoser"
    return END


def build_workflow(nodes: dict[str, Node] | None = None):
    """Compile a bounded graph with injectable role nodes."""
    nodes = nodes or {}
    graph = StateGraph(WorkflowState)
    graph.add_node("planner", nodes.get("planner", _default_node("planner", "planned")))
    graph.add_node("executor", nodes.get("executor", _default_node("executor", "executed")))
    graph.add_node("diagnoser", nodes.get("diagnoser", _default_node("diagnoser", "diagnosed")))
    graph.add_node("verifier", nodes.get("verifier", _default_node("verifier", "passed")))
    graph.add_node("repairer", nodes.get("repairer", _default_node("repairer", "stopped")))
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", "diagnoser")
    graph.add_edge("diagnoser", "verifier")
    graph.add_conditional_edges("verifier", _route_after_verifier)
    graph.add_conditional_edges("repairer", _route_after_repairer)
    return graph.compile()


def run_workflow(initial_state: WorkflowState | None = None) -> WorkflowState:
    """Run the deterministic smoke path or an injected production graph."""
    state = initial_state or {"run_id": "local-smoke", "repair_attempts": 0}
    return build_workflow().invoke(state)
