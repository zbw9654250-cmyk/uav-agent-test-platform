"""Verify a prepared public Mixed120 benchmark package."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def verify(root: Path) -> dict[str, Any]:
    manifest = load(root / "manifest.public.json")
    cases = manifest.get("cases")
    if manifest.get("schema") != "mixed120_public_benchmark_v1":
        raise ValueError("unsupported public manifest schema")
    if not isinstance(cases, list) or len(cases) != 120:
        raise ValueError("public manifest must contain 120 cases")

    snapshot_info = manifest.get("rag_snapshot")
    if snapshot_info:
        snapshot_path = Path(str(snapshot_info["path"]))
        if snapshot_path.is_absolute() or ".." in snapshot_path.parts:
            raise ValueError(f"non-relative RAG snapshot path: {snapshot_path}")
        snapshot = root / snapshot_path
        if not snapshot.is_file() or sha256(snapshot) != snapshot_info["sha256"]:
            raise ValueError("RAG snapshot is missing or has a hash mismatch")
        if load(snapshot).get("schema") != "ablation_frozen_public_rag_v2i":
            raise ValueError("unexpected RAG snapshot schema")

    seen: set[str] = set()
    for case in cases:
        case_id = str(case.get("case_id", ""))
        if not case_id or case_id in seen:
            raise ValueError(f"duplicate or missing case id: {case_id}")
        seen.add(case_id)
        for key in ("truth_path", "truth_case_primary_fault", "truth_event_count"):
            if key in case:
                raise ValueError(f"private field in public case: {key}")
        for path_key, hash_key in (("task_path", "task"), ("observations_path", "observations")):
            relative = Path(str(case[path_key]))
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"non-relative public path: {relative}")
            path = root / relative
            if not path.is_file():
                raise FileNotFoundError(path)
            if sha256(path) != case["sha256"][hash_key]:
                raise ValueError(f"hash mismatch: {path}")

        task = load(root / case["task_path"])
        if task.get("schema") not in {"g3_ground_multilevel_v1", "ablation_public_ground_test_v1"}:
            raise ValueError(f"unexpected task schema: {case_id}")
        header = (root / case["observations_path"]).read_text(encoding="utf-8").splitlines()[0]
        if header != "sim_time_s,commanded_elevator_rad,measured_elevator_rad":
            raise ValueError(f"unexpected observations schema: {case_id}")

    return {
        "valid": True,
        "schema": manifest["schema"],
        "cases": len(cases),
        "evaluation_cells": manifest.get("evaluation_cells"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify public Mixed120 files and hashes")
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    result = verify(args.package)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
