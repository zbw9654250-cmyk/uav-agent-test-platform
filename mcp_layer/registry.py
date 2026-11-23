"""Single local registry used by the MCP server and Agent runners.

The Agent never imports ``agent.tool_registry.dispatch`` directly. This module
is the policy boundary that can later be replaced by a stdio or HTTP MCP client
without changing role orchestration.
"""
from __future__ import annotations

import pathlib
import sys
import threading
from typing import Any

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent import tool_registry as _local  # noqa: E402

TOOLS = _local.TOOLS
MCP_TOOLS = list(TOOLS) + [{
    "type": "function",
    "function": {
        "name": "retrieve_public_knowledge",
        "description": "通过本地 MCP RAG 服务检索公开证据。",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "maxLength": 1000},
            "role": {"type": "string", "enum": ["planner", "executor", "diagnoser", "verifier", "repairer"]},
            "scenario_id": {"type": "string", "maxLength": 128},
            "top_k": {"type": "integer", "minimum": 1, "maximum": 8},
        }, "required": ["query", "role"], "additionalProperties": False},
    },
}, {
    "type": "function",
    "function": {
        "name": "repair_workflow_failure",
        "description": "通过 MCP 执行一次受限的工作流修复、回放验证和审计记录。",
        "parameters": {"type": "object", "properties": {
            "stage": {"type": "string", "enum": ["planner", "executor", "diagnoser", "verifier", "repairer", "rag"]},
            "error_code": {"type": "string", "maxLength": 80},
            "details": {"type": "string", "maxLength": 300},
        }, "required": ["stage", "error_code"], "additionalProperties": False},
    },
}, {
    "type": "function",
    "function": {
        "name": "verify_workflow_recovery",
        "description": "检查受限工作流修复是否已应用并完成回放验证。",
        "parameters": {"type": "object", "properties": {
            "recovery_ref": {"type": "string", "maxLength": 128},
        }, "required": ["recovery_ref"], "additionalProperties": False},
    },
}]

_FALLBACK_RETRIEVER: Any = None
_FALLBACK_AGENTIC: Any = None
_FALLBACK_RETRIEVER_LOCK = threading.Lock()


def _fallback_retriever():
    """Return one process-local retriever for gateway outage fallback.

    Keeping the instance alive is important because it owns the BGE-M3 encoder
    and the HTTP Qdrant client.  Constructing it for every MCP call repeatedly
    loaded the multi-gigabyte embedding model and caused long validation stalls.
    """
    global _FALLBACK_RETRIEVER
    if _FALLBACK_RETRIEVER is not None:
        return _FALLBACK_RETRIEVER
    with _FALLBACK_RETRIEVER_LOCK:
        if _FALLBACK_RETRIEVER is None:
            from rag.gateway.retriever import HybridRetriever
            _FALLBACK_RETRIEVER = HybridRetriever()
    return _FALLBACK_RETRIEVER


def _fallback_agentic_retriever():
    global _FALLBACK_AGENTIC
    if _FALLBACK_AGENTIC is not None:
        return _FALLBACK_AGENTIC
    with _FALLBACK_RETRIEVER_LOCK:
        if _FALLBACK_AGENTIC is None:
            from rag.gateway.agentic import AgenticRetriever
            _FALLBACK_AGENTIC = AgenticRetriever(_fallback_retriever())
    return _FALLBACK_AGENTIC


def _rag(arguments: dict[str, Any]) -> dict[str, Any]:
    from agent.rag_client import retrieve
    result = retrieve(arguments["query"], arguments["role"], arguments.get("scenario_id"), arguments.get("top_k", 4))
    if result.get("status") == "unavailable":
        # Keep offline development usable while preserving the same MCP boundary.
        result = _fallback_agentic_retriever().retrieve(
            arguments["query"], arguments["role"], arguments.get("scenario_id"),
            arguments.get("top_k", 4), arguments.get("max_attempts", 2)
        )
        result.setdefault("warnings", []).append("gateway_unavailable_local_mcp_fallback")
    return result


def _repair(arguments: dict[str, Any]) -> dict[str, Any]:
    stage = arguments["stage"]
    failure = _local.classify_workflow_failure(stage, arguments["error_code"], arguments.get("details", ""))
    if failure.get("status") != "classified":
        return {"status": "rejected", "failure": failure}
    category = failure.get("category")
    action = {"rag": "requery_rag", "handoff": "replan", "timeout": "retry_tool",
              "nonrecoverable_request": "stop_and_report"}.get(category, "retry_tool")
    proposal = _local.propose_workflow_recovery(failure["failure_ref"], action)
    if proposal.get("status") != "proposed":
        return {"status": "rejected", "failure": failure, "proposal": proposal}
    proposal_snapshot = dict(proposal)
    applied = _local.apply_workflow_recovery(proposal["recovery_ref"])
    verified = _local.verify_workflow_recovery(proposal["recovery_ref"])
    return {"status": "succeeded" if verified.get("verified") else "pending",
            "failure": failure, "proposal": proposal_snapshot, "applied": applied, "verification": verified}


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Dispatch one tool through the MCP policy boundary."""
    if not isinstance(arguments, dict):
        return {"error": "invalid_arguments"}
    if name == "retrieve_public_knowledge":
        return _rag(arguments)
    if name == "repair_workflow_failure":
        return _repair(arguments)
    if name == "verify_workflow_recovery":
        return _local.verify_workflow_recovery(arguments.get("recovery_ref", ""))
    return _local.dispatch(name, arguments)

