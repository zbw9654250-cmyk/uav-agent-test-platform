from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "benchmark" / "mixed120"


class Mixed120PackageTests(unittest.TestCase):
    def test_public_manifest_has_120_cases_and_no_truth_fields(self) -> None:
        manifest = json.loads((PACKAGE / "manifest.public.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "mixed120_public_benchmark_v1")
        self.assertEqual(manifest["case_count"], 120)
        self.assertEqual(len(manifest["cases"]), 120)
        for case in manifest["cases"]:
            self.assertNotIn("truth_path", case)
            self.assertNotIn("truth_case_primary_fault", case)
            self.assertNotIn("truth_event_count", case)

    def test_public_file_hashes_match_manifest(self) -> None:
        manifest = json.loads((PACKAGE / "manifest.public.json").read_text(encoding="utf-8"))
        for case in manifest["cases"]:
            for path_key, hash_key in (("task_path", "task"), ("observations_path", "observations")):
                path = PACKAGE / case[path_key]
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(digest, case["sha256"][hash_key])


if __name__ == "__main__":
    unittest.main()
