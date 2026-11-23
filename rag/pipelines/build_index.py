"""Build a deterministic BM25 sparse index from public chunks."""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAG = ROOT / "rag"
CHUNKS = RAG / "chunks" / "chunks.jsonl"
OUT = RAG / "index" / "bm25" / "index.json"

sys.path.insert(0, str(RAG / "gateway"))
from bm25 import build_index_payload  # noqa: E402


def build() -> dict:
    rows = []
    if CHUNKS.exists():
        with CHUNKS.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rows.append(json.loads(line))
    payload = build_index_payload(rows)
    payload["index_sha256"] = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps({"chunks": len(build()["chunks"])}, ensure_ascii=False))
