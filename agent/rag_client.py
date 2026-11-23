"""Small read-only client for the local RAG gateway."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


def retrieve(query: str, role: str, scenario_id: str | None = None, top_k: int = 4) -> dict[str, Any]:
    base = os.environ.get("UAV_RAG_BASE_URL", "http://127.0.0.1:8102").rstrip("/")
    payload: dict[str, Any] = {"query": query, "role": role, "top_k": max(1, min(int(top_k), 8))}
    if scenario_id:
        payload["scenario_id"] = scenario_id
    mode = os.environ.get("UAV_RAG_MODE", "agentic").lower()
    paths = ["/v1/agentic-retrieve", "/v1/retrieve"] if mode != "legacy" else ["/v1/retrieve"]
    last_error: Exception | None = None
    for path in paths:
        req = urllib.request.Request(
            base + path,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code != 404:
                break
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_error = exc
            break
    return {"status": "unavailable", "code": "RAG_GATEWAY_UNAVAILABLE",
            "detail": str(last_error)[:200] if last_error else "unknown_error"}
