"""Create a public, metadata-only audit for the SFT datasets.

The script deliberately does not copy or emit message bodies, private answers,
absolute paths, or model outputs. It reads the local dataset roots and writes a
small manifest that can be committed to a public repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any


ACTIVE_SPLITS = (
    "train",
    "validation",
    "test",
    "online_validation",
    "online_test",
)
OFFLINE_SPLITS = ("train", "validation", "test")
PUBLIC_METADATA_FILES = (
    "dataset_info.json",
    "FILE_MANIFEST.json",
    "isolation_report.json",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def count_records(path: Path) -> dict[str, Any]:
    count = 0
    sources: Counter[str] = Counter()
    task_types: Counter[str] = Counter()
    sample_families: Counter[str] = Counter()
    template_families: Counter[str] = Counter()
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            count += 1
            sources[str(record.get("source", "unknown"))] += 1
            task_types[str(record.get("task_type", "unknown"))] += 1
            sample_families[str(record.get("sample_family", "unknown"))] += 1
            provenance = record.get("metadata", {})
            template_families[str(provenance.get("template_family", "unknown"))] += 1
    return {
        "count": count,
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "sources": dict(sorted(sources.items())),
        "task_types": dict(sorted(task_types.items())),
        "sample_families": dict(sorted(sample_families.items())),
        "template_families": dict(sorted(template_families.items())),
    }


def message_file_metadata(root: Path, split: str) -> dict[str, Any] | None:
    path = root / f"{split}.messages.jsonl"
    if not path.exists():
        return None
    return {
        "messages_file": path.name,
        "messages_bytes": path.stat().st_size,
        "messages_sha256": sha256_file(path),
    }


def metadata_index(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in PUBLIC_METADATA_FILES:
        path = root / name
        if path.exists():
            result[name] = {
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
    return result


def candidate_summary(candidate_root: Path | None) -> dict[str, Any] | None:
    if candidate_root is None or not candidate_root.exists():
        return None
    report_path = candidate_root / "yield_report.json"
    seal_path = candidate_root / "candidate_seal.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    seal = json.loads(seal_path.read_text(encoding="utf-8")) if seal_path.exists() else {}
    return {
        "dataset_id": "G3_simulation_sft_v2",
        "status": "candidate_only",
        "training_eligible": bool(report.get("training_eligible", False)),
        "human_approved": int(report.get("human_approved", 0)),
        "automatic_checks_pass": bool(report.get("automatic_checks_pass", False)),
        "source_episodes": report.get("source_episodes"),
        "unique_candidates": report.get("unique_candidates"),
        "candidate_yield_per_episode": report.get("candidate_yield_per_episode"),
        "candidate_counts": report.get("candidate_counts", {}),
        "by_split": report.get("by_split", {}),
        "diagnostic_states": report.get("diagnostic_states", {}),
        "template_families": report.get("template_families"),
        "diversity_limit": report.get("diversity_limit"),
        "revision": report.get("revision"),
        "candidate_sha256": seal.get("candidates_sha256"),
        "yield_report_sha256": seal.get("yield_report_sha256"),
        "private_files_excluded": True,
    }


def load_isolation_summary(root: Path) -> dict[str, Any]:
    report = json.loads((root / "isolation_report.json").read_text(encoding="utf-8"))
    keep = (
        "schema",
        "seed",
        "input_samples",
        "active_counts",
        "quarantine_count",
        "quarantine_by_source_task",
        "sample_accounting_passed",
        "online_groups_by_fold",
        "online_rows_by_fold",
        "isolation_checks",
        "limitations",
    )
    return {key: report[key] for key in keep if key in report}


def build_manifest(dataset_root: Path, candidate_root: Path | None) -> dict[str, Any]:
    splits = {}
    for split in ACTIVE_SPLITS:
        path = dataset_root / f"{split}.records.jsonl"
        if path.exists():
            splits[split] = count_records(path)
            splits[split].update(message_file_metadata(dataset_root, split) or {})
    offline_total = sum(splits[name]["count"] for name in OFFLINE_SPLITS if name in splits)
    online_total = sum(splits[name]["count"] for name in ("online_validation", "online_test") if name in splits)
    return {
        "schema": "uav_sft_public_manifest_v1",
        "generated_for": "uav-agent-platform-jd-release",
        "actual_training_dataset": {
            "dataset_id": "agent_dataset_isolated_v1",
            "role": "historical_sft_input",
            "format": "ShareGPT messages with role/content/loss/tool-call fields",
            "offline_total": offline_total,
            "online_total_excluded_from_sft": online_total,
            "splits": splits,
            "metadata_files": metadata_index(dataset_root),
            "isolation": load_isolation_summary(dataset_root),
            "training_binding": "sft_agent_isolated_v1_train",
            "source_note": "The current training split is mixed-source. G3 is one source among G3, G3_online_agent_replay, ToolACE, AgentRefine and MAST.",
        },
        "candidate_synthetic_build": candidate_summary(candidate_root),
        "publication_policy": {
            "raw_messages_published": False,
            "records_published": False,
            "private_answers_published": False,
            "reason": "The local bundle contains historical traces, model outputs and third-party source material. Publish metadata and sanitized schema examples only.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--candidate-root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = build_manifest(args.dataset_root, args.candidate_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
