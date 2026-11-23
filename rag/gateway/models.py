"""Small dependency-free request/response helpers for the RAG gateway."""
from __future__ import annotations

from typing import Any


def retrieval_request(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("request must be an object")
    query = data.get("query")
    role = data.get("role")
    if not isinstance(query, str) or not query.strip() or len(query) > 2000:
        raise ValueError("query must be a non-empty string of at most 2000 characters")
    if role not in {"planner", "executor", "diagnoser", "verifier", "repairer", "evaluator"}:
        raise ValueError("unknown role")
    return {
        "query": query.strip(),
        "role": role,
        "intent_ref": data.get("intent_ref"),
        "scenario_id": data.get("scenario_id"),
        "top_k": max(1, min(int(data.get("top_k", 8)), 8)),
        "allowed_sensitivity": data.get("allowed_sensitivity", ["public"]),
    }


def error_response(code: str, message: str) -> dict[str, Any]:
    return {"retrieval_ref": None, "status": code, "items": [], "warnings": [message]}
