from __future__ import annotations

import pathlib
import sys
import unittest
import json
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from agent.multi_agent import classify_intent, run  # noqa: E402
from agent.repairer import Repairer, sanitize_public_detail  # noqa: E402


class RepairerTests(unittest.TestCase):
    def test_intent_relevant_and_unrelated(self):
        self.assertEqual(
            classify_intent("请执行 G3 仿真地面测试")["label"],
            "uav_simulation_ground_test",
        )
        self.assertEqual(classify_intent("请介绍一下这个项目")["label"], "unrelated")
        self.assertEqual(classify_intent("请检查 RAG 知识库")["label"], "unrelated")

    def test_failure_details_are_public_and_bounded(self):
        self.assertIn("redacted", sanitize_public_detail("truth at D:\\private\\episode"))
        self.assertLessEqual(len(sanitize_public_detail("x" * 500)), 300)

    def test_retry_is_revalidated(self):
        calls: list[tuple[str, dict]] = []

        def fake_tool(name: str, arguments: dict):
            calls.append((name, arguments))
            if name == "repair_workflow_failure":
                return {
                    "status": "succeeded",
                    "proposal": {"recovery_ref": "recovery_1", "action": "retry_tool"},
                    "verification": {"verified": True},
                }
            if name == "verify_workflow_recovery":
                return {"verified": True, "status": "verified"}
            raise AssertionError(name)

        repairer = Repairer(fake_tool, max_attempts=2)
        result = repairer.recover(
            "executor", "JOB_REF_MISSING", "public handoff missing",
            rerun=lambda action, attempt: {
                "verified": action == "retry_tool" and attempt == 1,
                "status": "succeeded",
            },
        )
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["action"], "retry_tool")
        self.assertEqual(len(result["trace"]), 1)
        self.assertEqual(calls[0][0], "repair_workflow_failure")

    def test_replan_budget_exhausts(self):
        def fake_tool(name: str, arguments: dict):
            if name == "repair_workflow_failure":
                return {
                    "status": "succeeded",
                    "proposal": {"recovery_ref": "recovery_2", "action": "replan"},
                    "verification": {"verified": True},
                }
            return {"verified": True, "status": "verified"}

        result = Repairer(fake_tool, max_attempts=2).recover(
            "planner", "PLAN_REF_MISSING", rerun=lambda action, attempt: {"verified": False}
        )
        self.assertEqual(result["status"], "exhausted")
        self.assertEqual(len(result["trace"]), 2)

    def test_stop_action_does_not_rerun(self):
        called = False

        def fake_tool(name: str, arguments: dict):
            return {
                "status": "succeeded",
                "proposal": {"recovery_ref": "recovery_3", "action": "stop_and_report"},
                "verification": {"verified": True},
            }

        def rerun(action: str, attempt: int):
            nonlocal called
            called = True
            return {"verified": True}

        result = Repairer(fake_tool, max_attempts=2).recover(
            "diagnoser", "DIAGNOSIS_REF_MISSING", rerun=rerun
        )
        self.assertEqual(result["status"], "stopped")
        self.assertFalse(called)

    def test_run_reenters_pipeline_after_repair(self):
        attempts = [
            {
                "ok": False,
                "failure": {"stage": "planner", "error_code": "PLAN_REF_MISSING", "details": "missing"},
                "result": {"final": "failed", "intent": {"label": "uav_simulation_ground_test"}},
            },
            {"ok": True, "result": {"final": "ok", "intent": {"label": "uav_simulation_ground_test"}}},
        ]

        requests: list[str] = []

        def fake_pipeline(request: str):
            requests.append(request)
            return attempts.pop(0)

        def fake_tool(name: str, arguments: dict):
            if name == "repair_workflow_failure":
                return {
                    "status": "succeeded",
                    "proposal": {"recovery_ref": "recovery_4", "action": "replan"},
                    "verification": {"verified": True},
                }
            return {"verified": True, "status": "verified"}

        with patch("agent.multi_agent._run_pipeline_once", side_effect=fake_pipeline), \
             patch("agent.multi_agent.call_tool", side_effect=fake_tool):
            result = run("请执行 G3 仿真地面测试")
        self.assertEqual(result["final"], "ok")
        self.assertEqual(result["repairer_status"], "repaired")
        self.assertEqual(result["workflow_recovery"]["status"], "repaired")
        self.assertIn("[recovery attempt=1 action=replan]", requests[1])
        json.dumps(result)

    def test_success_trace_declares_repairer_not_needed(self):
        with patch(
            "agent.multi_agent._run_pipeline_once",
            return_value={
                "ok": True,
                "result": {
                    "final": "ok",
                    "roles": {"planner": {"role": "planner"}},
                },
            },
        ):
            result = run("请执行 G3 仿真地面测试")
        self.assertEqual(result["repairer_status"], "not_needed")
        self.assertEqual(result["roles"]["repairer"]["final"], "not_needed")
        self.assertEqual(result["workflow_recovery"]["status"], "not_needed")


if __name__ == "__main__":
    unittest.main()
