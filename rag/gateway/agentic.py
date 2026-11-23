"""Stateful Agentic RAG controller over the existing hybrid retriever.

The retriever remains the dense BGE-M3 plus BM25 implementation.  This module
adds query routing, evidence grading, role-aware rewriting and bounded retry.
It is deterministic by default so the gateway remains usable without an LLM.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

try:
    from .bm25 import tokens
    from .retriever import HybridRetriever
except ImportError:  # direct python rag/gateway/app.py execution
    from bm25 import tokens
    from retriever import HybridRetriever


class AgenticRagState(TypedDict, total=False):
    query: str
    role: str
    scenario_id: str | None
    top_k: int
    max_attempts: int
    attempt: int
    query_history: list[str]
    items: list[dict[str, Any]]
    base_result: dict[str, Any]
    grade: dict[str, Any]
    trace: list[dict[str, Any]]
    status: str
    warnings: list[str]
    retrieval_ref: str
    retrieval_mode: str
    embedding_status: str
    agentic: dict[str, Any]


ROLE_HINTS = {
    "planner": ("公开测试规程", "test plan", "RC2"),
    "executor": ("ground test", "plan_ref", "run_ground_test"),
    "diagnoser": ("公开观测", "tracking_rmse_rad", "metric definition"),
    "verifier": ("evidence report", "privacy", "units metrics"),
    "repairer": ("workflow recovery", "repair", "replay"),
}


def _trace_event(node: str, state: AgenticRagState, **details: Any) -> dict[str, Any]:
    event = {"node": node, "attempt": int(state.get("attempt", 0))}
    event.update({key: value for key, value in details.items() if value is not None})
    return event


def _route_query(state: AgenticRagState) -> dict[str, Any]:
    query = str(state.get("query", "")).strip()
    role = state.get("role", "")
    if not query:
        return {"status": "invalid_request", "trace": [_trace_event("route_query", state, decision="reject_empty_query")]}
    if role not in ROLE_HINTS:
        return {"status": "invalid_request", "trace": [_trace_event("route_query", state, decision="reject_unknown_role")]}
    return {"status": "retrieve", "query_history": [query],
            "trace": [_trace_event("route_query", state, decision="retrieve", role=role)]}


def _retrieve(state: AgenticRagState, retriever: HybridRetriever) -> dict[str, Any]:
    result = retriever.retrieve(
        str(state["query"]), str(state["role"]), state.get("scenario_id"), int(state.get("top_k", 4))
    )
    trace = list(state.get("trace", []))
    trace.append(_trace_event(
        "hybrid_retrieve", state, retrieval_mode=result.get("retrieval_mode"),
        result_status=result.get("status"), item_count=len(result.get("items", [])),
    ))
    return {"base_result": result, "items": result.get("items", []), "trace": trace,
            "status": result.get("status", "no_evidence")}


def _grade(state: AgenticRagState) -> dict[str, Any]:
    query_terms = set(tokens(str(state.get("query", ""))))
    items = state.get("items", [])
    joined = " ".join(str(item.get("text", "")) for item in items)
    matched = sorted(term for term in query_terms if term in joined)
    coverage = len(matched) / max(1, len(query_terms))
    top_score = max((float(item.get("score", 0.0)) for item in items), default=0.0)
    has_evidence = bool(items) and (coverage >= 0.20 or top_score >= 0.20)
    grade = {
        "accepted": has_evidence,
        "coverage": round(coverage, 4),
        "matched_terms": matched[:24],
        "top_score": round(top_score, 6),
        "item_count": len(items),
    }
    trace = list(state.get("trace", []))
    trace.append(_trace_event("grade_evidence", state, accepted=has_evidence,
                              coverage=grade["coverage"], top_score=grade["top_score"]))
    return {"grade": grade, "trace": trace, "status": "accepted" if has_evidence else "rewrite"}


def _rewrite(state: AgenticRagState) -> dict[str, Any]:
    query = str(state.get("query", "")).strip()
    role = str(state.get("role", ""))
    history = list(state.get("query_history", []))
    hints = ROLE_HINTS.get(role, ())
    additions = [hint for hint in hints if hint.lower() not in query.lower()]
    rewritten = (query + " " + " ".join(additions[:2])).strip()
    if rewritten == query:
        rewritten = query + " public evidence"
    history.append(rewritten)
    trace = list(state.get("trace", []))
    trace.append(_trace_event("rewrite_query", state, query=rewritten))
    return {"query": rewritten, "query_history": history,
            "attempt": int(state.get("attempt", 0)) + 1,
            "status": "retrieve", "trace": trace}


def _route_after_grade(state: AgenticRagState) -> str:
    if state.get("status") == "accepted":
        return "finalize"
    if int(state.get("attempt", 0)) >= int(state.get("max_attempts", 2)):
        return "finalize"
    return "rewrite_query"


def _finalize(state: AgenticRagState) -> dict[str, Any]:
    base = dict(state.get("base_result", {}))
    grade = dict(state.get("grade", {}))
    accepted = bool(grade.get("accepted"))
    warnings = list(base.get("warnings", []))
    if not accepted:
        warnings.append("agentic_rag_evidence_grade_below_threshold")
    raw = json.dumps({"role": state.get("role"), "queries": state.get("query_history", []),
                      "ids": [item.get("chunk_id") for item in state.get("items", [])]},
                     ensure_ascii=False, sort_keys=True)
    ref = "agentic_retrieval_" + hashlib.sha256(raw.encode()).hexdigest()[:16]
    mode = str(base.get("retrieval_mode", "unknown"))
    if mode == "hybrid_dense_bge_m3_bm25":
        mode = "agentic_hybrid_dense_bge_m3_bm25"
    elif mode == "bm25_fallback":
        mode = "agentic_hybrid_bm25_fallback"
    return {
        "retrieval_ref": ref,
        "status": "ok" if accepted else "no_evidence",
        "items": state.get("items", []),
        "retrieval_mode": mode,
        "embedding_status": base.get("embedding_status", "unknown"),
        "warnings": warnings,
        "agentic": {
            "attempts": int(state.get("attempt", 0)) + 1,
            "max_attempts": int(state.get("max_attempts", 2)) + 1,
            "query_history": state.get("query_history", []),
            "grade": grade,
            "trace": state.get("trace", []),
        },
    }


def build_agentic_graph(retriever: HybridRetriever | None = None):
    retriever = retriever or HybridRetriever()
    graph = StateGraph(AgenticRagState)
    graph.add_node("route_query", _route_query)
    graph.add_node("retrieve", lambda state: _retrieve(state, retriever))
    graph.add_node("grade_evidence", _grade)
    graph.add_node("rewrite_query", _rewrite)
    graph.add_node("finalize", _finalize)
    graph.add_edge(START, "route_query")
    graph.add_conditional_edges("route_query", lambda state: "retrieve" if state.get("status") == "retrieve" else "finalize")
    graph.add_edge("retrieve", "grade_evidence")
    graph.add_conditional_edges("grade_evidence", _route_after_grade)
    graph.add_edge("rewrite_query", "retrieve")
    graph.add_edge("finalize", END)
    return graph.compile()


class AgenticRetriever:
    def __init__(self, retriever: HybridRetriever | None = None):
        self.graph = build_agentic_graph(retriever)

    def retrieve(self, query: str, role: str, scenario_id: str | None, top_k: int,
                 max_attempts: int = 2) -> dict[str, Any]:
        initial: AgenticRagState = {
            "query": query, "role": role, "scenario_id": scenario_id,
            "top_k": top_k, "max_attempts": max(0, min(int(max_attempts), 3)),
            "attempt": 0, "query_history": [], "trace": [],
        }
        state = self.graph.invoke(initial)
        public_keys = (
            "retrieval_ref", "status", "items", "retrieval_mode", "embedding_status",
            "warnings", "agentic",
        )
        return {key: state[key] for key in public_keys if key in state}
