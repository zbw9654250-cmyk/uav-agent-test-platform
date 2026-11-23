"""Verify the public SFT manifest without requiring the raw datasets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


EXPECTED_COUNTS = {
    "train": 15040,
    "validation": 5311,
    "test": 5438,
    "online_validation": 116,
    "online_test": 114,
}


def verify(manifest: dict) -> list[str]:
    errors: list[str] = []
    if manifest.get("schema") != "uav_sft_public_manifest_v1":
        errors.append("unexpected schema")
    actual = manifest.get("actual_training_dataset", {})
    if actual.get("dataset_id") != "agent_dataset_isolated_v1":
        errors.append("unexpected actual dataset id")
    splits = actual.get("splits", {})
    for split, expected in EXPECTED_COUNTS.items():
        count = splits.get(split, {}).get("count")
        if count != expected:
            errors.append(f"{split} count {count!r} != {expected}")
    if actual.get("offline_total") != 25789:
        errors.append("offline total must be 25789")
    if actual.get("online_total_excluded_from_sft") != 230:
        errors.append("online excluded total must be 230")
    candidate = manifest.get("candidate_synthetic_build") or {}
    if candidate.get("status") != "candidate_only":
        errors.append("candidate build must be candidate_only")
    if candidate.get("human_approved") != 0:
        errors.append("candidate build must have zero human approvals")
    if candidate.get("training_eligible") is not False:
        errors.append("candidate build must not be training eligible")
    serialized = json.dumps(manifest, ensure_ascii=False)
    if "private_files_excluded" not in serialized:
        errors.append("candidate private-file policy is missing")
    if "D:/" in serialized or "C:/" in serialized:
        errors.append("absolute local paths must not be in manifest")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    errors = verify(json.loads(args.manifest.read_text(encoding="utf-8")))
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        raise SystemExit(1)
    print("SFT manifest valid")


if __name__ == "__main__":
    main()
