"""HTTP gateway for ACL-filtered hybrid BGE-M3/Qdrant retrieval."""
from __future__ import annotations

import argparse
import http.server
import json
from typing import Any

try:
    from .models import error_response, retrieval_request
except ImportError:  # direct ``python rag/gateway/app.py`` execution
    from models import error_response, retrieval_request
try:
    from .retriever import HybridRetriever
except ImportError:
    from retriever import HybridRetriever
try:
    from .agentic import AgenticRetriever
except ImportError:
    from agentic import AgenticRetriever

RETRIEVER = HybridRetriever()
AGENTIC_RETRIEVER = AgenticRetriever(RETRIEVER)


def retrieve(data: dict[str, Any]) -> dict[str, Any]:
    request = retrieval_request(data)
    return RETRIEVER.retrieve(request["query"], request["role"], request.get("scenario_id"), request["top_k"])


def agentic_retrieve(data: dict[str, Any]) -> dict[str, Any]:
    request = retrieval_request(data)
    return AGENTIC_RETRIEVER.retrieve(
        request["query"], request["role"], request.get("scenario_id"), request["top_k"],
        int(data.get("max_attempts", 2)),
    )


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/health":
            self.send_error(404)
            return
        self._write({"status": "ok", "service": "rag_gateway",
                     "retrieval_mode": "agentic_over_hybrid_dense_bge_m3_bm25",
                     "agentic_endpoint": "/v1/agentic-retrieve",
                     "sparse_method": "bm25", "embedding_status": RETRIEVER.vector_status,
                     "note": "每次检索响应中的 retrieval_mode 才表示本次是否使用向量"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path not in {"/v1/retrieve", "/v1/agentic-retrieve"}:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            result = agentic_retrieve(payload) if self.path == "/v1/agentic-retrieve" else retrieve(payload)
            status = 200 if result.get("status") == "ok" else 422
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            result = error_response("invalid_request", str(exc))
            status = 400
        self._write(result, status)

    def _write(self, result: dict[str, Any], status: int = 200) -> None:
        payload = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_: Any) -> None:
        return


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8102)
    args = parser.parse_args()
    http.server.ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()

