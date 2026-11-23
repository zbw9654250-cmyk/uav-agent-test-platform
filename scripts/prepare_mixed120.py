"""Prepare the public portion of the Mixed120 benchmark.

The source manifest contains evaluator-only truth paths and labels.  This
script copies only public task and observation files and writes a relative,
public manifest with the public file hashes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def public_case(case: dict[str, Any], output_root: Path) -> dict[str, Any]:
    case_id = str(case["case_id"])
    target = output_root / "public" / "cases" / case_id
    target.mkdir(parents=True, exist_ok=True)

    task_source = Path(str(case["task_path"]))
    observations_source = Path(str(case["observations_path"]))
    if not task_source.is_file() or not observations_source.is_file():
        raise FileNotFoundError(f"public files missing for {case_id}")

    task_target = target / "task.json"
    observations_target = target / "observations.csv"
    shutil.copyfile(task_source, task_target)
    shutil.copyfile(observations_source, observations_target)

    task = load_json(task_target)
    if task.get("schema") not in {"g3_ground_multilevel_v1", "ablation_public_ground_test_v1"}:
        raise ValueError(f"unexpected task schema for {case_id}")
    header = observations_target.read_text(encoding="utf-8").splitlines()[0]
    expected_header = "sim_time_s,commanded_elevator_rad,measured_elevator_rad"
    if header != expected_header:
        raise ValueError(f"unexpected observations header for {case_id}")

    relative = Path("public") / "cases" / case_id
    return {
        "case_id": case_id,
        "task_schema": task["schema"],
        "task_path": (relative / "task.json").as_posix(),
        "observations_path": (relative / "observations.csv").as_posix(),
        "sha256": {
            "task": sha256(task_target),
            "observations": sha256(observations_target),
        },
        "replay_clock": case.get("replay_clock", {}),
    }


def public_summary(source: dict[str, Any], cases: list[dict[str, Any]], rag_snapshot: dict[str, str] | None) -> dict[str, Any]:
    selection = source.get("selection", {})
    return {
        "schema": "mixed120_public_benchmark_v1",
        "dataset_version": "mixed120-2026-11-08",
        "description": "Public inputs for the UAV G3 synthetic single-fault and multi-fault benchmark.",
        "task": "ground-test fault diagnosis from public task and observation data",
        "case_count": len(cases),
        "selection": {
            "single_fault": selection.get("single_fault"),
            "multifault": selection.get("multifault"),
            "single_by_label": selection.get("single_by_label", {}),
            "multifault_by_stratum": selection.get("multifault_by_stratum", {}),
        },
        "conditions": [
            {
                "id": "RAW64_RAG",
                "description": "64 uniformly sampled public raw observations with the frozen public RAG snapshot.",
            },
            {
                "id": "T2_RAG",
                "description": "Structured tool input with the same frozen public RAG snapshot.",
            },
        ],
        "evaluation_cells": len(cases) * 2,
        "truth_policy": "Truth labels and evaluator-only files are excluded from this public package.",
        "cases": cases,
    }
    if rag_snapshot:
        summary["rag_snapshot"] = rag_snapshot


def write_aggregate_summary(report_path: Path, output_root: Path) -> None:
    if not report_path.exists():
        return
    report = load_json(report_path)
    summary = {
        "schema": "mixed120_public_aggregate_summary_v1",
        "source_schema": report.get("schema"),
        "counts": report.get("counts", {}),
        "final_validation": report.get("final_validation", {}),
        "arm_stats": report.get("arm_stats", {}),
        "note": "Aggregate benchmark results only. Per-case truth and model outputs remain evaluator-only.",
    }
    destination = output_root / "results" / "aggregate_summary.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare the public Mixed120 benchmark package")
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--aggregate-report", type=Path)
    parser.add_argument("--rag-snapshot", type=Path)
    parser.add_argument("--clean", action="store_true", help="remove the output directory before copying")
    args = parser.parse_args()

    if args.clean and args.output_dir.exists():
        for generated in ("public", "results", "manifest.public.json"):
            target = args.output_dir / generated
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    source = load_json(args.source_manifest)
    source_cases = source.get("cases")
    if not isinstance(source_cases, list) or len(source_cases) != 120:
        raise ValueError("Mixed120 manifest must contain exactly 120 cases")

    cases = [public_case(case, args.output_dir) for case in source_cases]
    rag_snapshot = None
    if args.rag_snapshot:
        if not args.rag_snapshot.is_file():
            raise FileNotFoundError(args.rag_snapshot)
        target = args.output_dir / "public" / "rag_snapshot.json"
        shutil.copyfile(args.rag_snapshot, target)
        snapshot = load_json(target)
        if snapshot.get("schema") != "ablation_frozen_public_rag_v2i":
            raise ValueError("unexpected RAG snapshot schema")
        rag_snapshot = {
            "path": "public/rag_snapshot.json",
            "sha256": sha256(target),
        }
    manifest = public_summary(source, cases, rag_snapshot)
    manifest_path = args.output_dir / "manifest.public.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_aggregate_summary(args.aggregate_report, args.output_dir)
    print(f"prepared {len(cases)} cases at {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
