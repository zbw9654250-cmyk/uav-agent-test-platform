"""Create a normalized, metadata-only view of public Markdown sources."""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAG = ROOT / "rag"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from chunk import front_matter  # noqa: E402


def build() -> int:
    source = RAG / "sources" / "public"
    output = RAG / "normalized"
    output.mkdir(parents=True, exist_ok=True)
    count = 0
    for path in sorted(source.rglob("*.md")):
        meta, body = front_matter(path.read_text(encoding="utf-8"))
        record = {
            "doc_id": meta.get("doc_id", path.stem),
            "doc_version": meta.get("version", "0.0.0"),
            "title": meta.get("title", path.stem),
            "kind": meta.get("kind", "reference"),
            "domain": meta.get("domain", "unknown"),
            "sensitivity": meta.get("sensitivity", "public"),
            "allowed_roles": meta.get("allowed_roles", []),
            "source_ref": meta.get("source_ref", str(path.relative_to(ROOT)).replace("\\", "/")),
            "body": body.strip(),
        }
        (output / f"{record['doc_id']}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1
    return count


if __name__ == "__main__":
    print(json.dumps({"documents": build()}, ensure_ascii=False))
