import json
import unittest
from pathlib import Path

from scripts.verify_sft_manifest import verify


class SftManifestTest(unittest.TestCase):
    def test_public_manifest_has_frozen_counts_and_candidate_boundary(self):
        path = Path(__file__).parents[1] / "sft" / "manifest.public.json"
        errors = verify(json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
