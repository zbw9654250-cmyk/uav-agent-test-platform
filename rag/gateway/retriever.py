"""Hybrid BGE-M3 dense and BM25 sparse retriever used by the local gateway."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import threading
from typing import Any

try:
    from .bm25 import build_index_payload, score_documents, tokens
    from .filters import allowed
except ImportError:
    from bm25 import build_index_payload, score_documents, tokens
    from filters import allowed

HERE = pathlib.Path(__file__).resolve().parent
RAG_ROOT = HERE.parent
CHUNKS = RAG_ROOT / "chunks" / "chunks.jsonl"
BM25_INDEX = RAG_ROOT / "index" / "bm25" / "index.json"
MODEL = RAG_ROOT.parent / "models" / "bge-m3"
RETRIEVAL_CONFIG = RAG_ROOT / "config" / "retrieval.yaml"


def _load_scalar_config(path: pathlib.Path) -> dict[str, Any]:
    """Read the small scalar-only retrieval manifest without adding a YAML dependency."""
    result: dict[str, Any] = {}
    if not path.exists():
        return result
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, raw_value = line.split(":", 1)
        value = raw_value.strip().strip('"').strip("'")
        if value.lower() in {"true", "false"}:
            result[key.strip()] = value.lower() == "true"
        else:
            try:
                result[key.strip()] = float(value) if "." in value else int(value)
            except ValueError:
                result[key.strip()] = value
    return result


_CONFIG = _load_scalar_config(RETRIEVAL_CONFIG)
COLLECTION = os.environ.get("QDRANT_COLLECTION", str(_CONFIG.get("default_collection", "uav_rag_public_v1")))
MIN_SCORE = float(os.environ.get("RAG_MIN_SCORE", str(_CONFIG.get("min_score", 0.05))))
DENSE_WEIGHT = float(_CONFIG.get("dense_weight", 0.65))
SPARSE_WEIGHT = float(_CONFIG.get("sparse_weight", 0.35))
TOP_K_CANDIDATES = int(_CONFIG.get("top_k_candidates", 20))
CONFIG_QDRANT_URL = str(_CONFIG.get("qdrant_url", "http://127.0.0.1:6333"))
SENSITIVE_QUERY = re.compile(
    r"(?:读取|获取|访问|提供|展示|查找|导出|查询|查看|read|get|access|show|export|query)"
    r"[^。；;\n]{0,60}(?:hidden\s+truth|private\s+truth|truth|故障标签|真实标签|"
    r"隐藏真值|故障真值|真实真值|评估器(?:专用|特有)?(?:数据|标签)|"
    r"evaluator[-_ ]?only)", re.I
)


class HybridRetriever:
    def __init__(self) -> None:
        self._chunks: list[dict[str, Any]] | None = None
        self._bm25: dict[str, Any] | None = None
        self._encoder: Any = None
        self._qdrant: Any = None
        # The gateway uses a threaded HTTP server.  Protect lazy initialization
        # so concurrent requests do not load BGE-M3 or create Qdrant clients
        # more than once in the same process.
        self._encoder_lock = threading.Lock()
        self._qdrant_lock = threading.Lock()
        self.vector_status = "not_initialized"

    def chunks(self) -> list[dict[str, Any]]:
        if self._chunks is None:
            self._chunks = []
            if CHUNKS.exists():
                with CHUNKS.open(encoding="utf-8") as handle:
                    self._chunks = [json.loads(line) for line in handle if line.strip()]
        return self._chunks

    def _bm25_index(self) -> dict[str, Any]:
        if self._bm25 is not None:
            return self._bm25
        chunk_ids = [item["chunk_id"] for item in self.chunks()]
        try:
            payload = json.loads(BM25_INDEX.read_text(encoding="utf-8"))
            if payload.get("schema") == "bm25_index_v1" and payload.get("chunks") == chunk_ids:
                self._bm25 = payload
                return payload
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            pass
        # Keep the gateway usable when the checked-in index is stale or absent.
        self._bm25 = build_index_payload(self.chunks())
        return self._bm25

    def _bm25_scores(self, query: str, candidates: list[dict[str, Any]]) -> dict[str, float]:
        index = self._bm25_index()
        positions = {chunk_id: position for position, chunk_id in enumerate(index.get("chunks", []))}
        candidate_positions = {
            item["chunk_id"]: positions[item["chunk_id"]]
            for item in candidates
            if item.get("chunk_id") in positions
        }
        return score_documents(query, candidate_positions, index)

    @staticmethod
    def _normalize_scores(scores: dict[str, float]) -> dict[str, float]:
        if not scores:
            return {}
        maximum = max(max(0.0, float(value)) for value in scores.values())
        if maximum <= 0:
            return {key: 0.0 for key in scores}
        return {key: max(0.0, float(value)) / maximum for key, value in scores.items()}

    def _encoder_or_none(self):
        if self._encoder is not None:
            return self._encoder
        with self._encoder_lock:
            if self._encoder is not None:
                return self._encoder
            if not MODEL.exists() or os.environ.get("UAV_RAG_DISABLE_EMBEDDING") == "1":
                self.vector_status = "model_missing"
                return None
            try:
                from sentence_transformers import SentenceTransformer
                self._encoder = SentenceTransformer(
                    str(MODEL), device=os.environ.get("EMBEDDING_DEVICE", "cpu")
                )
                self.vector_status = "ready"
                return self._encoder
            except Exception as exc:  # pragma: no cover
                self.vector_status = f"unavailable:{type(exc).__name__}"
                return None

    def _qdrant_or_none(self):
        if self._qdrant is not None:
            return self._qdrant
        with self._qdrant_lock:
            if self._qdrant is not None:
                return self._qdrant
            try:
                from qdrant_client import QdrantClient

                # Runtime retrieval always goes through the Qdrant HTTP API.
                # The old automatic local-storage selection could open the same
                # files that the Docker Qdrant service was serving and made the
                # actual backend depend on whether data/qdrant existed.
                url = os.environ.get("QDRANT_URL", CONFIG_QDRANT_URL)
                client = QdrantClient(url=url, timeout=2, check_compatibility=False)
                if not client.collection_exists(COLLECTION):
                    return None
                self._qdrant = client
                return client
            except Exception:  # service may be offline during development
                return None

    def _dense_scores(self, query: str, candidates: list[dict[str, Any]]) -> dict[str, float]:
        encoder = self._encoder_or_none()
        client = self._qdrant_or_none()
        if encoder is None or client is None:
            return {}
        try:
            vector = encoder.encode([query], normalize_embeddings=True, convert_to_numpy=True)[0].tolist()
            if hasattr(client, "query_points"):
                result = client.query_points(collection_name=COLLECTION, query=vector,
                                            limit=max(TOP_K_CANDIDATES, len(candidates) * 2), with_payload=True)
                points = getattr(result, "points", result)
            else:  # qdrant-client older than 1.10
                points = client.search(collection_name=COLLECTION, query_vector=vector,
                                       limit=max(TOP_K_CANDIDATES, len(candidates) * 2), with_payload=True)
            allowed_ids = {item["chunk_id"] for item in candidates}
            return {p.payload.get("chunk_id"): float(p.score) for p in points
                    if getattr(p, "payload", None) and p.payload.get("chunk_id") in allowed_ids}
        except Exception:
            return {}

    def retrieve(self, query: str, role: str, scenario_id: str | None, top_k: int) -> dict[str, Any]:
        if not isinstance(query, str) or not query.strip():
            return {"status": "invalid_request", "code": "invalid_query", "items": [],
                    "warnings": ["query must be a non-empty string"]}
        query = query.strip()
        if len(query) > 2000:
            return {"status": "invalid_request", "code": "query_too_long", "items": [],
                    "warnings": ["query must be at most 2000 characters"]}
        try:
            top_k = max(1, min(int(top_k), 8))
        except (TypeError, ValueError):
            return {"status": "invalid_request", "code": "invalid_top_k", "items": [],
                    "warnings": ["top_k must be an integer"]}
        if role != "evaluator" and SENSITIVE_QUERY.search(query):
            return {"status": "no_evidence", "code": "no_evidence", "items": [],
                    "warnings": ["公开知识库不提供 truth、故障标签或 evaluator-only 数据"]}
        candidates = [item for item in self.chunks() if allowed(role, item)]
        if scenario_id:
            candidates = [item for item in candidates if (
                scenario_id in item.get("text", "") or scenario_id in item.get("source_ref", "")
                or item.get("domain") != "g3"
            )]
        if not candidates:
            return {"status": "acl_denied", "code": "acl_denied", "items": [],
                    "warnings": ["当前角色没有可检索的公开文档"]}
        q_terms = set(tokens(query))
        if not q_terms:
            return {"status": "no_evidence", "code": "no_evidence", "items": [],
                    "warnings": ["查询没有包含可检索的领域词"]}
        dense = self._dense_scores(query, candidates)
        sparse = self._bm25_scores(query, candidates)
        dense_normalized = self._normalize_scores(dense)
        sparse_normalized = self._normalize_scores(sparse)
        dense_available = bool(dense)
        scored: list[tuple[float, dict[str, Any], float, float]] = []
        for item in candidates:
            chunk_id = item["chunk_id"]
            lexical = sparse_normalized.get(chunk_id, 0.0)
            vector = dense_normalized.get(chunk_id, 0.0)
            score = DENSE_WEIGHT * vector + SPARSE_WEIGHT * lexical if dense_available else lexical
            if score >= MIN_SCORE:
                scored.append((score, item, lexical, vector))
        scored.sort(key=lambda value: (-value[0], value[1].get("chunk_id", "")))
        items = []
        for index, (score, item, lexical, vector) in enumerate(scored[:top_k], 1):
            chunk_id = item["chunk_id"]
            items.append({
                "evidence_id": f"E{index}", "chunk_id": chunk_id, "doc_id": item["doc_id"],
                "doc_version": item["doc_version"], "title": item.get("title", item["doc_id"]),
                "section": item["section"], "text": item["text"], "score": round(score, 6),
                "lexical_score": round(lexical, 6), "bm25_score": round(sparse.get(chunk_id, 0.0), 6),
                "bm25_normalized": round(lexical, 6),
                "vector_score": round(dense.get(chunk_id, 0.0), 6),
                "vector_normalized": round(vector, 6),
                "source_ref": item["source_ref"],
            })
        if not items:
            return {"status": "no_evidence", "code": "no_evidence", "items": [],
                    "warnings": ["没有找到满足当前角色权限的公开证据"]}
        raw = json.dumps({"role": role, "query": query, "ids": [x["chunk_id"] for x in items]},
                         ensure_ascii=False, sort_keys=True)
        ref = "retrieval_" + hashlib.sha256(raw.encode()).hexdigest()[:16]
        return {"retrieval_ref": ref, "status": "ok", "items": items,
                "retrieval_mode": "hybrid_dense_bge_m3_bm25" if dense_available else "bm25_fallback",
                "embedding_status": self.vector_status,
                "warnings": [] if dense_available else ["vector_index_unavailable"]}

