"""Run the dependency-light LangGraph workflow smoke path."""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from agent.langgraph_workflow import run_workflow


if __name__ == "__main__":
    result = run_workflow({"run_id": "langgraph-smoke", "repair_attempts": 0})
    print(json.dumps(result, ensure_ascii=False, indent=2))
