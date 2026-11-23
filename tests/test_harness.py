import unittest

from agent.handoff_protocol import create_handoff
from harness.evaluator import evaluate_trace
from harness.policy import enforce_role_tool


class HarnessTests(unittest.TestCase):
    def test_public_trace_passes(self):
        handoff = create_handoff(
            run_id="run_demo", from_role="planner", to_role="executor", status="ready",
            artifact_ref="plan_demo", public_summary={"scenario_id": "demo"},
        ).as_dict()
        trace = {
            "run_id": "run_demo",
            "roles": {role: {} for role in ("planner", "executor", "diagnoser", "verifier")},
            "handoff_events": [handoff],
        }
        result = evaluate_trace(trace)
        self.assertEqual(result["status"], "passed")

    def test_role_tool_policy(self):
        result = enforce_role_tool("planner", "run_ground_test", {"planner": {"validate_test_plan"}})
        self.assertFalse(result["allowed"])


if __name__ == "__main__":
    unittest.main()
