"""Normalize public Markdown sources into auditable JSONL chunks."""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAG = ROOT / "rag"
SOURCE = RAG / "sources" / "public"
OUT = RAG / "chunks" / "chunks.jsonl"


def front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("unterminated front matter")
    meta: dict[str, Any] = {}
    for line in text[4:end].splitlines():
        if not line.strip() or ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            meta[key.strip()] = [x.strip() for x in value[1:-1].split(",") if x.strip()]
        else:
            meta[key.strip()] = value.strip('"')
    return meta, text[end + len("\n---\n") :]


def chunks_for_file(path: pathlib.Path) -> list[dict[str, Any]]:
    meta, body = front_matter(path.read_text(encoding="utf-8"))
    title = meta.get("title", path.stem)
    sections: list[tuple[str, list[str]]] = []
    current = "overview"
    buf: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^#{1,3}\s+(.+)$", line)
        if m:
            if any(x.strip() for x in buf):
                sections.append((current, buf))
            current, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    if any(x.strip() for x in buf):
        sections.append((current, buf))
    rows = []
    for section_no, (section, lines) in enumerate(sections):
        text = "\n".join(lines).strip()
        if not text:
            continue
        # Keep chunks bounded without splitting a line-level constraint.
        pieces = [text[i : i + 3600] for i in range(0, len(text), 3600)]
        for part_no, piece in enumerate(pieces):
            raw = json.dumps({"doc": meta.get("doc_id", path.stem), "section": section, "part": part_no, "text": piece}, ensure_ascii=False, sort_keys=True)
            rows.append({
                "chunk_id": f"{meta.get('doc_id', path.stem)}#s{section_no}_p{part_no}",
                "doc_id": meta.get("doc_id", path.stem),
                "doc_version": meta.get("version", "0.0.0"),
                "title": title,
                "section": section,
                "text": piece,
                "kind": meta.get("kind", "reference"),
                "domain": meta.get("domain", "unknown"),
                "sensitivity": meta.get("sensitivity", "public"),
                "allowed_roles": meta.get("allowed_roles", []),
                "source_ref": meta.get("source_ref", str(path.relative_to(ROOT)).replace("\\", "/")),
                "content_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                "status": "active",
            })
    return rows


def build() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(SOURCE.rglob("*.md")):
        rows.extend(chunks_for_file(path))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    (OUT.parent / "chunk_manifest.json").write_text(json.dumps({"chunk_count": len(rows), "source_root": "sources/public"}, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


if __name__ == "__main__":
    print(json.dumps({"chunks": len(build())}, ensure_ascii=False))
