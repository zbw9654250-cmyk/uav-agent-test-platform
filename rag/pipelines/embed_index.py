"""Encode public RAG chunks with BGE-M3 and index them in Qdrant."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import time
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAG = ROOT / "rag"
CHUNKS = RAG / "chunks" / "chunks.jsonl"
DEFAULT_MODEL = ROOT / "models" / "bge-m3"
MANIFEST = RAG / "index" / "qdrant" / "embedding_manifest.json"
COLLECTION = os.environ.get("QDRANT_COLLECTION", "uav_rag_public_v1")


def load_chunks() -> list[dict[str, Any]]:
    if not CHUNKS.exists():
        raise FileNotFoundError(f"missing chunk file: {CHUNKS}")
    with CHUNKS.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def load_encoder(model_path: pathlib.Path):
    if not model_path.exists():
        raise FileNotFoundError(
            f"BGE-M3 weights are missing at {model_path}. Run scripts/download_bge_m3.py first."
        )
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("install rag/requirements.txt before indexing") from exc
    return SentenceTransformer(str(model_path), device=os.environ.get("EMBEDDING_DEVICE", "cpu"))


def qdrant_client(url: str | None):
    try:
        from qdrant_client import QdrantClient
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("install rag/requirements.txt before indexing") from exc
    return QdrantClient(url=url or "http://127.0.0.1:6333", timeout=30, check_compatibility=False)


def build(model_path: pathlib.Path, url: str | None,
          collection: str = COLLECTION, batch_size: int = 16) -> dict[str, Any]:
    rows = load_chunks()
    encoder = load_encoder(model_path)
    texts = [row["title"] + "\n" + row["section"] + "\n" + row["text"] for row in rows]
    vectors = encoder.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                            show_progress_bar=True, convert_to_numpy=True)
    vector_size = int(vectors.shape[1])
    client = qdrant_client(url)
    from qdrant_client.http import models
    if client.collection_exists(collection):
        client.delete_collection(collection)
    client.create_collection(collection_name=collection,
                             vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
                             on_disk_payload=False)
    points = []
    for row, vector in zip(rows, vectors):
        payload = {key: row.get(key) for key in (
            "chunk_id", "doc_id", "doc_version", "title", "section", "text",
            "source_ref", "domain", "kind", "sensitivity", "allowed_roles", "status",
        )}
        points.append(models.PointStruct(id=hashlib.sha256(row["chunk_id"].encode()).hexdigest()[:32],
                                         vector=vector.tolist(), payload=payload))
    for offset in range(0, len(points), batch_size):
        client.upsert(collection_name=collection, points=points[offset:offset + batch_size], wait=True)
    manifest = {
        "schema": "uav_embedding_index_v1", "collection": collection, "chunk_count": len(rows),
        "vector_size": vector_size, "distance": "Cosine", "embedding_model": "BAAI/bge-m3",
        "model_path": str(model_path), "normalized": True,
        "created_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "chunk_manifest_sha256": hashlib.sha256(CHUNKS.read_bytes()).hexdigest(),
        "backend": "qdrant_http",
    }
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=str(DEFAULT_MODEL))
    parser.add_argument("--qdrant-url", default=os.environ.get("QDRANT_URL"))
    parser.add_argument("--collection", default=COLLECTION)
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()
    print(json.dumps(build(pathlib.Path(args.model), args.qdrant_url,
                           args.collection, args.batch_size), ensure_ascii=False, indent=2))

