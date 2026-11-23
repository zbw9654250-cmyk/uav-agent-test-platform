"""M4 launcher: execute one approved uav-simulation scenario inside Ubuntu/WSL.

This wrapper does not accept a scenario path from the model. It uses the checked-in
normal scenario by default and invokes the frozen runner through WSL. Run it from
WSL after confirming the uav-simulation runtime and entering the simulator environment.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

try:
    from .tool_registry import NORMAL_SCENARIO, _public_plan_from_scenario
except ImportError:
    from tool_registry import NORMAL_SCENARIO, _public_plan_from_scenario
from mcp_layer.registry import call_tool


def _path_env(name: str, default: str, suffix: str) -> str:
    """Recover a path if pasted export commands were accidentally joined."""
    legacy = name.replace("UAV_SIM_", "UAV_G3_")
    value = os.environ.get(name, os.environ.get(legacy, default)).replace("\r", "")
    candidates = []
    for part in value.split("\n"):
        candidate = part.strip().strip("'\"")
        candidate = re.sub(r"^export\s+[A-Za-z_][A-Za-z0-9_]*=", "", candidate)
        candidates.append(candidate.strip().strip("'\""))
    for candidate in candidates:
        if candidate.endswith(suffix):
            return candidate
    return value.strip().strip("'\"")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--root", default=os.environ.get("UAV_SIM_ROOT", os.environ.get("UAV_G3_ROOT", str(pathlib.Path.home() / "uav-sim"))))
    p.add_argument("--check-dir", default=_path_env(
        "UAV_SIM_CHECK_DIR", str(pathlib.Path(__file__).resolve().parents[1] / "simulation" / "uav-simulation" / "workflows"),
        "simulation/uav-simulation/workflows"))
    p.add_argument("--scenario", default=_path_env(
        "UAV_SIM_SCENARIO", str(pathlib.Path(__file__).resolve().parents[1] / "simulation" / "uav-simulation" / "workflows" / "scenarios" / "normal.scenario.json"),
        "normal.scenario.json"))
    p.add_argument("--out-root", default=_path_env(
        "UAV_SIM_OUT_ROOT", str(pathlib.Path(__file__).resolve().parents[1] / "runs" / "simulation" / "agent_m4"), "agent_m4"))
    p.add_argument("--distro", default=os.environ.get("UAV_WSL_DISTRO", ""))
    args = p.parse_args()

    scenario_path = pathlib.Path(args.scenario)
    # When launched by Windows Python, the WSL /mnt/c path is not a Windows path.
    # Validate the identical checked-in copy locally, while passing the WSL path
    # unchanged to the Ubuntu command below.
    local_scenario_path = scenario_path if scenario_path.exists() else NORMAL_SCENARIO
    scenario = json.loads(local_scenario_path.read_text(encoding="utf-8"))
    result = call_tool("validate_test_plan", {"public_plan": _public_plan_from_scenario(scenario)})
    if not result.get("valid"):
        raise SystemExit(f"M3 plan validation failed: {result}")

    # The exact command runs in Ubuntu. Shell quoting is applied to fixed arguments;
    # no model-supplied command or path is accepted here.
    cmd = ["python", f"{args.check_dir}/frozen_source/run_episode.py",
           "--root", args.root, "--scenario", args.scenario,
           "--out", f"{args.out_root}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"]
    env_script = args.root.rstrip("/") + "/jsbsim_ardupilot_quickstart/enter_env.sh"
    shell_cmd = "source " + shlex.quote(env_script) + " && exec " + " ".join(shlex.quote(x) for x in cmd)
    if os.name == "nt":
        wsl = ["wsl.exe"] + (["-d", args.distro] if args.distro else []) + ["bash", "-lc", shell_cmd]
    else:
        # The script is also intended to be run directly from the Ubuntu WSL
        # terminal; nesting wsl.exe there would target a second WSL instance.
        wsl = ["bash", "-lc", shell_cmd]
    print(json.dumps({"plan_ref": result["plan_ref"], "command": cmd,
                      "note": "M4 starts one real uav-simulation episode in Ubuntu; private stdout is not model input."}, ensure_ascii=False))
    completed = subprocess.run(wsl, text=True)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
