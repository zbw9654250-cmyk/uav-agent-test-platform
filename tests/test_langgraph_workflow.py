import unittest

from agent.langgraph_workflow import run_workflow


class LangGraphWorkflowTests(unittest.TestCase):
    def test_default_graph_reaches_verifier(self):
        result = run_workflow({"run_id": "test-run", "repair_attempts": 0})
        self.assertEqual(result["status"], "passed")
        self.assertEqual(
            [item["from_role"] for item in result["handoffs"]],
            ["planner", "executor", "diagnoser", "verifier"],
        )


if __name__ == "__main__":
    unittest.main()
