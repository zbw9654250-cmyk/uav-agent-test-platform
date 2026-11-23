"""Run a no-network, no-GPU public workflow smoke demo."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.tool_registry import _public_plan_from_scenario, validate_test_plan


SCENARIO = ROOT / "simulation" / "uav-simulation" / "workflows" / "scenarios" / "normal.scenario.json"


def main() -> None:
    scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
    result = validate_test_plan(_public_plan_from_scenario(scenario))
    observation = json.loads((ROOT / "examples" / "public_observation.json").read_text(encoding="utf-8"))
    print(json.dumps({"plan_validation": result, "public_observation": observation}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
