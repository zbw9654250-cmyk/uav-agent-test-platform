import unittest

from agent.handoff_protocol import create_handoff, validate_handoff


class HandoffProtocolTests(unittest.TestCase):
    def test_handoff_is_public_and_valid(self):
        envelope = create_handoff(
            run_id="run_demo",
            from_role="planner",
            to_role="executor",
            status="ready",
            artifact_ref="plan_demo",
            evidence_refs=["rag_demo"],
            public_summary={"plan": {"channel": "RC2"}, "private_truth": "drop-me"},
        )
        data = envelope.as_dict()
        self.assertTrue(validate_handoff(data)["valid"])
        self.assertNotIn("private_truth", data["public_summary"])

    def test_forbidden_edge_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "handoff_edge_forbidden"):
            create_handoff(run_id="run_demo", from_role="planner", to_role="diagnoser", status="ready")


if __name__ == "__main__":
    unittest.main()
