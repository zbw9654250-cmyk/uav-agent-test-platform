"""Build the public RAG release from checked-in source documents."""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAG = ROOT / "rag"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from chunk import build as build_chunks  # noqa: E402
from build_index import build as build_index  # noqa: E402
from normalize import build as build_normalized  # noqa: E402


def main() -> None:
    normalized_count = build_normalized()
    rows = build_chunks()
    index = build_index()
    source_hashes = {}
    for path in sorted((RAG / "sources" / "public").rglob("*")):
        if path.is_file():
            source_hashes[str(path.relative_to(ROOT)).replace("\\", "/")] = hashlib.sha256(path.read_bytes()).hexdigest()
    release_id = "rag_public_" + time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    manifest = {
        "release_id": release_id,
        "status": "built",
        "source_hashes": source_hashes,
        "chunk_count": len(rows),
        "normalized_documents": normalized_count,
        "index_schema": "hybrid_dense_bge_m3_bm25_v2",
        "public_only": True,
        "embedding_model": "BAAI/bge-m3",
        "embedding_dimension": 1024,
        "vector_store": "Qdrant",
        "collection": "uav_rag_public_v1",
        "vector_manifest": "rag/index/qdrant/embedding_manifest.json",
        "notes": "Chunk and BM25 indexes are rebuilt here. Run rag/pipelines/embed_index.py after ingestion when source chunks change to refresh Qdrant vectors.",
    }
    (RAG / "manifests").mkdir(exist_ok=True)
    (RAG / "manifests" / "latest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
