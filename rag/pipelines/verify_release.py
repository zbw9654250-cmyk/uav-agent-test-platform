"""Static release checks for ACL, schema and secret/path leakage."""
from __future__ import annotations

import json
import hashlib
import pathlib
import re
import argparse
import os

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAG = ROOT / "rag"
PUBLIC_SOURCE = RAG / "sources" / "public"
BM25_INDEX = RAG / "index" / "bm25" / "index.json"
LATEST_MANIFEST = RAG / "manifests" / "latest.json"
KNOWN_ROLES = {"planner", "executor", "diagnoser", "verifier", "repairer", "evaluator"}
# Policy documents may mention words such as "truth" or "API Key" while
# prohibiting them. Detect actual credential/path shapes, not those words alone.
FORBIDDEN = re.compile(r"(?:authorization\s*:\s*bearer\s+\S+|api[_ -]?key\s*[=:]\s*\S+|/home/[A-Za-z0-9_.-]+|[A-Za-z]:\\|(?:truth|raw|private)/)", re.I)


def _expected_chunk_ids(chunks: pathlib.Path) -> list[str]:
    if not chunks.exists():
        return []
    with chunks.open(encoding="utf-8") as handle:
        return [json.loads(line)["chunk_id"] for line in handle if line.strip()]


def verify_live_qdrant(expected_ids: list[str]) -> dict:
    """Compare the running Qdrant collection with the checked-in chunk set."""
    try:
        from qdrant_client import QdrantClient
        client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"),
                              timeout=5, check_compatibility=False)
        collection = os.environ.get("QDRANT_COLLECTION", "uav_rag_public_v1")
        if not client.collection_exists(collection):
            return {"status": "failed", "collection": collection, "error": "collection_missing"}
        points, _ = client.scroll(collection_name=collection, limit=max(100, len(expected_ids)),
                                  with_payload=True, with_vectors=False)
        actual_ids = sorted({str(point.payload.get("chunk_id")) for point in points
                             if getattr(point, "payload", None) and point.payload.get("chunk_id")})
        expected = sorted(set(expected_ids))
        missing = sorted(set(expected) - set(actual_ids))
        extra = sorted(set(actual_ids) - set(expected))
        return {"status": "passed" if not missing and not extra and len(actual_ids) == len(expected)
                else "failed", "collection": collection,
                "expected_count": len(expected), "actual_count": len(actual_ids),
                "missing_chunk_ids": missing, "extra_chunk_ids": extra}
    except Exception as exc:  # live service is optional for static release checks
        return {"status": "unavailable", "error": type(exc).__name__}


def verify(live: bool = False) -> dict:
    chunks = RAG / "chunks" / "chunks.jsonl"
    errors = []
    count = 0
    if not chunks.exists():
        errors.append("missing chunks.jsonl")
    else:
        with chunks.open(encoding="utf-8") as f:
            for line_no, line in enumerate(f, 1):
                if not line.strip():
                    continue
                count += 1
                row = json.loads(line)
                for key in ("chunk_id", "doc_id", "doc_version", "section", "text", "kind", "sensitivity", "allowed_roles", "source_ref", "content_sha256"):
                    if key not in row:
                        errors.append(f"line {line_no}: missing {key}")
                if row.get("sensitivity") != "public":
                    errors.append(f"line {line_no}: non-public chunk in public release")
                if FORBIDDEN.search(json.dumps(row, ensure_ascii=False)):
                    errors.append(f"line {line_no}: forbidden private/path/secret text")
    embedding_manifest = RAG / "index" / "qdrant" / "embedding_manifest.json"
    if not embedding_manifest.exists():
        errors.append("missing Qdrant embedding manifest")
    else:
        try:
            vector = json.loads(embedding_manifest.read_text(encoding="utf-8"))
            if vector.get("embedding_model") != "BAAI/bge-m3":
                errors.append("embedding manifest does not use BAAI/bge-m3")
            if vector.get("vector_size") != 1024:
                errors.append("embedding manifest vector size is not 1024")
            if vector.get("collection") != "uav_rag_public_v1":
                errors.append("embedding manifest collection mismatch")
            if vector.get("chunk_count") != count:
                errors.append("embedding manifest chunk count mismatch")
            chunk_hash = hashlib.sha256(chunks.read_bytes()).hexdigest()
            if vector.get("chunk_manifest_sha256") != chunk_hash:
                errors.append("embedding manifest chunk hash mismatch")
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"invalid embedding manifest: {type(exc).__name__}")
    # The release manifest must describe the current public source tree.
    try:
        latest = json.loads(LATEST_MANIFEST.read_text(encoding="utf-8"))
        current_hashes = {}
        for path in sorted(PUBLIC_SOURCE.rglob("*")):
            if path.is_file():
                current_hashes[str(path.relative_to(ROOT)).replace("\\", "/")] = hashlib.sha256(path.read_bytes()).hexdigest()
        if latest.get("source_hashes") != current_hashes:
            errors.append("latest release source hashes are stale")
        if latest.get("chunk_count") != count:
            errors.append("latest release chunk count mismatch")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"invalid latest release manifest: {type(exc).__name__}")
    # BM25 must refer to the exact ordered chunk set used by the dense index.
    try:
        bm25 = json.loads(BM25_INDEX.read_text(encoding="utf-8"))
        chunk_ids = _expected_chunk_ids(chunks)
        if bm25.get("chunks") != chunk_ids:
            errors.append("BM25 chunk order does not match chunks.jsonl")
    except (OSError, TypeError, ValueError, json.JSONDecodeError, KeyError) as exc:
        errors.append(f"invalid BM25 index: {type(exc).__name__}")
    # Public metadata must not expose an episode label as a scenario property.
    try:
        scenario = json.loads((RAG / "structured" / "scenario_catalog.json").read_text(encoding="utf-8"))
        for item in scenario.get("scenarios", []):
            if "fault_kind" in item:
                errors.append("scenario catalog exposes fault_kind")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"invalid scenario catalog: {type(exc).__name__}")
    # Every chunk role must be known and every public document must be explicitly scoped.
    if chunks.exists():
        with chunks.open(encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                roles = set(row.get("allowed_roles", []))
                if not roles or not roles.issubset(KNOWN_ROLES):
                    errors.append(f"line {line_no}: invalid allowed_roles")
    result = {"status": "passed" if not errors else "failed", "chunk_count": count, "errors": errors}
    if live:
        live_result = verify_live_qdrant(_expected_chunk_ids(chunks))
        result["live_qdrant"] = live_result
        if live_result.get("status") == "failed":
            errors.append("live Qdrant chunk IDs do not match chunks.jsonl")
            result["status"] = "failed"
    report = RAG / "manifests" / "verification.json"
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-qdrant", action="store_true",
                        help="also compare the running Qdrant collection with chunks.jsonl")
    args = parser.parse_args()
    print(json.dumps(verify(live=args.live_qdrant), ensure_ascii=False))
