"""M3: validate a public plan against the frozen uav-simulation scenario."""
from __future__ import annotations

import json
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
try:
    from .tool_registry import NORMAL_SCENARIO, _public_plan_from_scenario
except ImportError:
    from tool_registry import NORMAL_SCENARIO, _public_plan_from_scenario
from mcp_layer.registry import call_tool


if __name__ == "__main__":
    scenario = json.loads(NORMAL_SCENARIO.read_text(encoding="utf-8"))
    plan = _public_plan_from_scenario(scenario)
    ok = call_tool("validate_test_plan", {"public_plan": plan})
    bad = dict(plan)
    bad["phases"] = list(plan["phases"][:-1])
    print(json.dumps({"valid_plan": ok, "invalid_plan": call_tool("validate_test_plan", {"public_plan": bad})},
                     ensure_ascii=False, indent=2))
