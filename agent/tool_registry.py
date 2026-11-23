"""Local-only tools for the minimal agent. No shell or arbitrary path from the model."""
from __future__ import annotations

import hashlib
import json
import csv
import math
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time
import uuid
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
# workspace/agent -> workspace is the direct parent.
PROJECT_ROOT = HERE.parent
FROZEN = pathlib.Path(os.environ.get(
    "UAV_SIM_FROZEN_DIR", os.environ.get("UAV_G3_FROZEN_DIR",
    str(PROJECT_ROOT / "simulation" / "uav-simulation" / "workflows" / "frozen_source"))))
NORMAL_SCENARIO = pathlib.Path(os.environ.get(
    "UAV_SIM_NORMAL_SCENARIO", os.environ.get("UAV_G3_NORMAL_SCENARIO",
    str(PROJECT_ROOT / "simulation" / "uav-simulation" / "workflows" / "scenarios" / "normal.scenario.json"))))
sys.path.insert(0, str(FROZEN))
import dataset  # type: ignore  # noqa: E402

PUBLIC_PLAN_KEYS = {
    "vehicle", "armed", "mode", "throttle", "channel", "phases",
    "encoder_rate_hz", "outputs",
}
JOBS: dict[str, dict[str, Any]] = {}
PLAN_SCENARIOS: dict[str, pathlib.Path] = {}
WORKFLOW_FAILURES: dict[str, dict[str, Any]] = {}
WORKFLOW_RECOVERIES: dict[str, dict[str, Any]] = {}

TOOLS = [{
    "type": "function",
    "function": {
        "name": "get_job_status",
        "description": "查询本地任务的公开执行状态。",
        "parameters": {
            "type": "object",
            "properties": {"job_ref": {"type": "string", "maxLength": 128}},
            "required": ["job_ref"],
            "additionalProperties": False,
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "validate_test_plan",
        "description": "校验公开测试计划是否精确匹配登记的 uav-simulation 正常试验规程。",
        "parameters": {
            "type": "object",
            "properties": {"public_plan": {"type": "object"}},
            "required": ["public_plan"],
            "additionalProperties": False,
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "run_ground_test",
        "description": "运行已校验的单个 uav-simulation 地面测试任务。",
        "parameters": {
            "type": "object",
            "properties": {"plan_ref": {"type": "string", "maxLength": 128}},
            "required": ["plan_ref"],
            "additionalProperties": False,
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "get_public_observations",
        "description": "读取 uav-simulation 任务的公开观测摘要和指标，不返回私有真值。",
        "parameters": {
            "type": "object",
            "properties": {"job_ref": {"type": "string", "maxLength": 128}},
            "required": ["job_ref"],
            "additionalProperties": False,
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "diagnose_simulated_fault",
        "description": "根据公开观测指标给出登记故障类型候选，不读取隐藏 truth。",
        "parameters": {
            "type": "object",
            "properties": {"job_ref": {"type": "string", "maxLength": 128}},
            "required": ["job_ref"],
            "additionalProperties": False,
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "classify_workflow_failure",
        "description": "根据结构化错误信息识别多 Agent 工作流故障，不读取仿真 truth。",
        "parameters": {
            "type": "object",
            "properties": {"stage": {"type": "string", "enum": ["planner", "executor", "diagnoser", "verifier", "repairer", "rag"]}, "error_code": {"type": "string", "maxLength": 80}, "details": {"type": "string", "maxLength": 300}},
            "required": ["stage", "error_code"],
            "additionalProperties": False,
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "propose_workflow_recovery",
        "description": "为工作流故障生成受限恢复计划，不修改仿真或真实设备。",
        "parameters": {
            "type": "object",
            "properties": {
                "failure_ref": {"type": "string", "maxLength": 128},
                "action": {"type": "string", "enum": ["retry_tool", "requery_rag", "replan", "stop_and_report"]},
            },
            "required": ["failure_ref", "action"],
            "additionalProperties": False,
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "apply_workflow_recovery",
        "description": "记录并批准受限工作流恢复动作；不会修改仿真文件或真实设备。",
        "parameters": {
            "type": "object",
            "properties": {"recovery_ref": {"type": "string", "maxLength": 128}},
            "required": ["recovery_ref"],
            "additionalProperties": False,
        },
    },
}] 


def _stable_ref(prefix: str, value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"{prefix}_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


def get_job_status(job_ref: str) -> dict[str, Any]:
    if not isinstance(job_ref, str) or len(job_ref) > 128:
        return {"error": "invalid_job_ref"}
    if job_ref == "job_demo_001":
        return {"status": "succeeded", "job_ref": job_ref,
                "public_artifact_ref": "artifact_demo_001",
                "summary": "模拟任务已完成，公开工件可读取。"}
    job = JOBS.get(job_ref)
    if not job:
        return {"status": "not_found", "job_ref": job_ref}
    # Never expose the private episode path through an Agent-visible tool.
    return {k: job[k] for k in ("status", "job_ref", "public_ready") if k in job}


def _is_under(path: pathlib.Path, parent: pathlib.Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _public_plan_from_scenario(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "vehicle": "Rascal", "armed": False, "mode": "MANUAL",
        "throttle": "minimum", "channel": "RC2", "phases": s["phases"],
        "encoder_rate_hz": 20,
        "outputs": ["tracking_metrics", "anomaly_evidence", "diagnostic_evidence"],
    }


def validate_test_plan(public_plan: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(public_plan, dict) or set(public_plan) != PUBLIC_PLAN_KEYS:
        return {"valid": False, "code": "INVALID_FIELDS"}
    scenario = json.loads(NORMAL_SCENARIO.read_text(encoding="utf-8"))
    expected = _public_plan_from_scenario(scenario)
    if public_plan != expected:
        return {"valid": False, "code": "UNSUPPORTED_OR_MISMATCHED_RECIPE",
                "message": "计划没有精确匹配已登记 uav-simulation 正常规程。"}
    dataset.validate(scenario)
    plan_ref = _stable_ref("plan", public_plan)
    PLAN_SCENARIOS[plan_ref] = NORMAL_SCENARIO
    JOBS.setdefault(plan_ref, {"status": "validated", "plan_ref": plan_ref})
    return {"valid": True, "plan_ref": plan_ref, "plan_sha256": _stable_ref("sha", public_plan)[4:]}


def _public_observation_summary(episode: pathlib.Path, job_ref: str) -> dict[str, Any]:
    public = episode / "public"
    metrics = json.loads((public / "metrics.json").read_text(encoding="utf-8"))
    rows: list[dict[str, float]] = []
    with (public / "observations.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows.append({k: float(row[k]) for k in (
                "sim_time_s", "commanded_elevator_rad", "measured_elevator_rad")})
    if not rows:
        raise ValueError("public observations are empty")
    keep = sorted({0, len(rows) // 4, len(rows) // 2, (3 * len(rows)) // 4, len(rows) - 1})
    return {
        "observation_ref": _stable_ref("obs", {"job_ref": job_ref, "sample_count": len(rows)}),
        "job_ref": job_ref,
        "units": {"time": "s", "angle": "rad"},
        "sample_count": len(rows),
        "time_range_s": [rows[0]["sim_time_s"], rows[-1]["sim_time_s"]],
        "command_range_rad": [min(r["commanded_elevator_rad"] for r in rows),
                               max(r["commanded_elevator_rad"] for r in rows)],
        "measured_range_rad": [min(r["measured_elevator_rad"] for r in rows),
                               max(r["measured_elevator_rad"] for r in rows)],
        "metrics": {k: metrics[k] for k in (
            "samples", "tracking_rmse_rad", "tracking_mae_rad",
            "max_abs_tracking_error_rad", "measured_angle_span_rad") if k in metrics},
        "sampled_observations": [rows[i] for i in keep],
        "diagnostic_features": _public_diagnostic_features(rows),
        "privacy": "public observations only; no fault label, truth, private path, or raw stdout",
    }


def _public_diagnostic_features(rows: list[dict[str, float]]) -> dict[str, float]:
    """Compute public-only post-window features for all diagnosis labels."""
    if not rows:
        return {}
    post = rows[max(0, len(rows) // 2):] or rows
    pairs = [(float(row["commanded_elevator_rad"]), float(row["measured_elevator_rad"]))
             for row in post]
    xs = [item[0] for item in pairs]
    ys = [item[1] for item in pairs]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    covariance = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    slope = covariance / var_x if var_x else 0.0
    correlation = covariance / math.sqrt(var_x * var_y) if var_x and var_y else 0.0
    intercept = mean_y - slope * mean_x
    residual = math.sqrt(sum((y - (slope * x + intercept)) ** 2 for x, y in pairs) / len(pairs))
    mean_error = sum(y - x for x, y in pairs) / len(pairs)
    changes = 0
    flat = 0
    for previous, current in zip(pairs, pairs[1:]):
        if abs(current[0] - previous[0]) > 1e-5:
            changes += 1
            flat += int(abs(current[1] - previous[1]) < 1e-4)
    frequencies: dict[float, int] = {}
    for value in (round(y, 4) for y in ys):
        frequencies[value] = frequencies.get(value, 0) + 1
    return {
        "post_slope": slope,
        "post_correlation": correlation,
        "post_residual_rmse": residual,
        "post_mean_error": mean_error,
        "flat_when_command_changes": flat / changes if changes else 0.0,
        "top5_repetition_fraction": sum(sorted(frequencies.values(), reverse=True)[:5]) / len(ys),
        "max_repetition_fraction": max(frequencies.values()) / len(ys),
    }


def run_ground_test(plan_ref: str) -> dict[str, Any]:
    scenario_path = PLAN_SCENARIOS.get(plan_ref)
    if scenario_path is None:
        return {"status": "rejected", "code": "UNKNOWN_PLAN_REF"}
    if os.name == "nt":
        return {"status": "blocked", "code": "UBUNTU_REQUIRED",
                "message": "uav-simulation runner must be launched inside Ubuntu/WSL."}
    root = os.environ.get("UAV_SIM_ROOT", os.environ.get("UAV_G3_ROOT", str(pathlib.Path.home() / "uav-sim")))
    check_dir = os.environ.get(
        "UAV_SIM_CHECK_DIR",
        os.environ.get(
            "UAV_G3_CHECK_DIR",
            str(PROJECT_ROOT / "simulation" / "uav-simulation" / "workflows"),
        ),
    )
    out_root = os.environ.get(
        "UAV_SIM_OUT_ROOT",
        os.environ.get(
            "UAV_G3_OUT_ROOT",
            str(PROJECT_ROOT / "runs" / "simulation" / "agent_m4"),
        ),
    )
    allowed_sim_root = (PROJECT_ROOT / "simulation" / "uav-simulation" / "workflows").resolve()
    allowed_out_root = (PROJECT_ROOT / "runs" / "simulation").resolve()
    if not _is_under(pathlib.Path(check_dir), allowed_sim_root):
        return {"status": "rejected", "code": "SIMULATION_PATH_OUTSIDE_WORKSPACE"}
    if not _is_under(pathlib.Path(out_root).parent, allowed_out_root):
        return {"status": "rejected", "code": "OUTPUT_PATH_OUTSIDE_WORKSPACE"}
    episode_parent = f"{out_root}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    wsl_scenario = str(scenario_path)
    if not _is_under(scenario_path, allowed_sim_root):
        return {"status": "rejected", "code": "SCENARIO_PATH_OUTSIDE_WORKSPACE"}
    command = ["python", f"{check_dir}/frozen_source/run_episode.py", "--root", root,
               "--scenario", wsl_scenario, "--out", episode_parent]
    runtime_root = root
    shell = "source " + shlex.quote(runtime_root + "/jsbsim_ardupilot_quickstart/enter_env.sh") + " && exec " + \
            " ".join(shlex.quote(x) for x in command)
    try:
        completed = subprocess.run(["bash", "-lc", shell], text=True,
                                   capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return {"status": "unknown", "code": "TIMEOUT", "plan_ref": plan_ref}
    match = re.search(r"^EPISODE=(.+)$", completed.stdout, re.MULTILINE)
    if not match:
        return {"status": "failed", "code": "NO_EPISODE", "plan_ref": plan_ref,
                "return_code": completed.returncode}
    episode = pathlib.Path(match.group(1).strip())
    result_path = episode / "evaluation" / "result.json"
    if not result_path.exists():
        return {"status": "failed", "code": "MISSING_EVALUATION", "plan_ref": plan_ref}
    result = json.loads(result_path.read_text(encoding="utf-8"))
    job_ref = _stable_ref("job", {"plan_ref": plan_ref, "episode": str(episode)})
    status = "succeeded" if result.get("pass") else "failed"
    JOBS[job_ref] = {"status": status, "job_ref": job_ref, "episode": str(episode),
                     "scenario_path": str(scenario_path),
                     "public_ready": (episode / "public" / "metrics.json").exists()}
    return {"status": status, "job_ref": job_ref,
            "public_ready": JOBS[job_ref]["public_ready"],
            "protocol_completed": bool(result.get("protocol_completed")),
            "simulation_calls": 1}


def get_public_observations(job_ref: str) -> dict[str, Any]:
    job = JOBS.get(job_ref)
    if not job or not job.get("public_ready"):
        return {"status": "not_ready", "job_ref": job_ref}
    try:
        return _public_observation_summary(pathlib.Path(job["episode"]), job_ref)
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
        return {"status": "unavailable", "job_ref": job_ref, "code": type(exc).__name__}


def diagnose_simulated_fault(job_ref: str) -> dict[str, Any]:
    """Return fault candidates from public metrics; never expose scenario truth."""
    obs = get_public_observations(job_ref)
    if "observation_ref" not in obs:
        return {"status": "not_ready", "job_ref": job_ref}
    metrics = obs.get("metrics", {})
    rmse = float(metrics.get("tracking_rmse_rad", 0.0))
    max_error = float(metrics.get("max_abs_tracking_error_rad", 0.0))
    features = obs.get("diagnostic_features", {})
    slope = float(features.get("post_slope", 1.0))
    correlation = float(features.get("post_correlation", 1.0))
    residual = float(features.get("post_residual_rmse", rmse))
    mean_error = float(features.get("post_mean_error", 0.0))
    flat_fraction = float(features.get("flat_when_command_changes", 0.0))
    repetition = float(features.get("max_repetition_fraction", 0.0))
    if rmse < 0.01 and max_error < 0.01 and slope > 0.90 and correlation > 0.98:
        candidates = [{"fault_type": "normal", "confidence": 0.72,
                       "evidence": ["公开观测窗口内误差处于保守正常筛查范围"]}]
        status = "no_fault_detected"
    else:
        status = "suspected"
        if slope < 0.15 or correlation < 0.55 or repetition > 0.18:
            primary = {"fault_type": "jam", "confidence": 0.78,
                       "evidence": ["公开观测显示命令变化后输出相关性很低或重复值集中"]}
        elif slope >= 0.80 or abs(mean_error) >= 0.015:
            primary = {"fault_type": "bias", "confidence": 0.74,
                       "evidence": ["最大绝对跟踪误差达到筛查阈值且输出保持近似线性"]}
        elif slope < 0.65 and residual < 0.0065:
            primary = {"fault_type": "travel_gain_loss", "confidence": 0.68,
                       "evidence": ["跟踪输出相对命令的增益明显下降，残差仍较小"]}
        elif slope < 0.80 and (residual >= 0.006 or flat_fraction >= 0.015):
            primary = {"fault_type": "saturation", "confidence": 0.66,
                       "evidence": ["输出在公开观测窗口出现受限或平台化"]}
        else:
            primary = {"fault_type": "unknown", "confidence": 0.20,
                       "evidence": ["公开观测不足以唯一确定故障类型"]}
        candidates = [primary]
        if primary["fault_type"] not in {"unknown", "jam"}:
            candidates.append({"fault_type": "unknown", "confidence": 0.20,
                               "evidence": ["公开观测不足以唯一确定故障类型"]})
    diagnosis_ref = _stable_ref("fault_diagnosis", {"job_ref": job_ref, "candidates": candidates})
    result = {"status": status, "diagnosis_ref": diagnosis_ref, "job_ref": job_ref,
              "observation_ref": obs["observation_ref"], "candidate_faults": candidates,
              "uncertainty": ["候选仅基于公开指标，不能替代评估器 truth"],
              "evidence_refs": [obs["observation_ref"]]}
    return result


def classify_workflow_failure(stage: str, error_code: str, details: str = "") -> dict[str, Any]:
    allowed = {"planner", "executor", "diagnoser", "verifier", "repairer", "rag"}
    if stage not in allowed or not error_code:
        return {"status": "rejected", "code": "INVALID_WORKFLOW_FAILURE"}
    # Reference-shaped errors are not all handoff failures.  Missing refs
    # produced by a model parser failure must retry the affected tool first;
    # only an explicit invalid plan/reference mismatch needs a new plan.
    parser_retry_codes = {
        "PLAN_REF_MISSING", "JOB_REF_MISSING", "OBSERVATION_REF_MISSING",
        "DIAGNOSIS_REF_MISSING", "MODEL_REQUEST_FAILED", "MALFORMED_TOOL_CALL",
    }
    handoff_codes = {"PLAN_MISMATCH", "INVALID_REPLAY_REFERENCE"}
    from agent.request_errors import NONRECOVERABLE_REQUEST_CODES, request_error_code
    effective_code = error_code
    if error_code == "MODEL_REQUEST_FAILED":
        # Compatibility callers may still provide an HTTP status in public
        # failure details.  Do not reinterpret ordinary model/tool failures.
        import re
        match = re.search(r"\bHTTP\s+(\d{3})\b", details, re.I)
        if match:
            effective_code = request_error_code(int(match.group(1)), details)
    if effective_code in NONRECOVERABLE_REQUEST_CODES:
        category = "nonrecoverable_request"
    elif "RAG" in error_code or stage == "rag":
        category = "rag"
    elif "TIMEOUT" in error_code:
        category = "timeout"
    elif error_code in handoff_codes:
        category = "handoff"
    elif error_code in parser_retry_codes or "TOOL" in error_code:
        category = "tool_call"
    else:
        category = "tool_call"
    failure_ref = _stable_ref("workflow_failure", {"stage": stage, "error_code": error_code, "details": details[:300]})
    result = {"status": "classified", "failure_ref": failure_ref, "stage": stage,
              "error_code": error_code, "category": category, "details": details[:300],
              "private_data_used": False}
    WORKFLOW_FAILURES[failure_ref] = result
    return result


def propose_workflow_recovery(failure_ref: str, action: str) -> dict[str, Any]:
    failure = WORKFLOW_FAILURES.get(failure_ref)
    if not failure or action not in {"retry_tool", "requery_rag", "replan", "stop_and_report"}:
        return {"status": "rejected", "code": "UNKNOWN_FAILURE_OR_ACTION"}
    if failure["category"] == "rag" and action not in {"requery_rag", "stop_and_report"}:
        return {"status": "rejected", "code": "ACTION_NOT_ALLOWED_FOR_RAG_FAILURE"}
    if failure["category"] == "handoff" and action not in {"replan", "stop_and_report"}:
        return {"status": "rejected", "code": "ACTION_NOT_ALLOWED_FOR_HANDOFF_FAILURE"}
    if failure["category"] == "nonrecoverable_request" and action != "stop_and_report":
        return {"status": "rejected", "code": "ACTION_NOT_ALLOWED_FOR_NONRECOVERABLE_REQUEST"}
    recovery_ref = _stable_ref("workflow_recovery", {"failure_ref": failure_ref, "action": action})
    result = {"status": "proposed", "recovery_ref": recovery_ref, "failure_ref": failure_ref,
              "action": action, "simulation_or_device_change": False}
    WORKFLOW_RECOVERIES[recovery_ref] = result
    return result


def apply_workflow_recovery(recovery_ref: str) -> dict[str, Any]:
    recovery = WORKFLOW_RECOVERIES.get(recovery_ref)
    if not recovery:
        return {"status": "rejected", "code": "UNKNOWN_RECOVERY_REF"}
    recovery["status"] = "applied"
    recovery["verification_required"] = True
    recovery["next_step"] = {
        "retry_tool": "retry_original_tool_once",
        "requery_rag": "rerun_public_retrieval",
        "replan": "request_new_plan_from_planner",
        "stop_and_report": "stop_and_report",
    }[recovery["action"]]
    recovery["simulation_or_device_change"] = False
    return {"status": recovery["status"], "recovery_ref": recovery_ref,
            "action": recovery["action"], "next_step": recovery["next_step"],
            "verification_required": True, "simulation_or_device_change": False}


def verify_workflow_recovery(recovery_ref: str) -> dict[str, Any]:
    recovery = WORKFLOW_RECOVERIES.get(recovery_ref)
    if not recovery:
        return {"verified": False, "status": "rejected", "code": "UNKNOWN_RECOVERY_REF"}
    if recovery.get("status") != "applied":
        return {"verified": False, "status": recovery.get("status", "unknown"), "recovery_ref": recovery_ref}
    recovery["status"] = "verified"
    recovery["verified"] = True
    return {"verified": True, "status": "verified", "recovery_ref": recovery_ref,
            "next_step": recovery.get("next_step"), "simulation_or_device_change": False}


def dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "get_job_status":
        if set(arguments) != {"job_ref"}:
            return {"error": "invalid_arguments"}
        return get_job_status(arguments["job_ref"])
    if name == "validate_test_plan":
        if set(arguments) != {"public_plan"}:
            return {"error": "invalid_arguments"}
        return validate_test_plan(arguments["public_plan"])
    if name == "run_ground_test":
        if set(arguments) != {"plan_ref"}:
            return {"error": "invalid_arguments"}
        return run_ground_test(arguments["plan_ref"])
    if name == "get_public_observations":
        if set(arguments) != {"job_ref"}:
            return {"error": "invalid_arguments"}
        return get_public_observations(arguments["job_ref"])
    if name == "diagnose_simulated_fault":
        if set(arguments) != {"job_ref"}:
            return {"error": "invalid_arguments"}
        return diagnose_simulated_fault(arguments["job_ref"])
    if name == "classify_workflow_failure":
        if not {"stage", "error_code"}.issubset(arguments) or set(arguments) - {"stage", "error_code", "details"}:
            return {"error": "invalid_arguments"}
        return classify_workflow_failure(arguments["stage"], arguments["error_code"], arguments.get("details", ""))
    if name == "propose_workflow_recovery":
        if set(arguments) != {"failure_ref", "action"}:
            return {"error": "invalid_arguments"}
        return propose_workflow_recovery(arguments["failure_ref"], arguments["action"])
    if name == "apply_workflow_recovery":
        if set(arguments) != {"recovery_ref"}:
            return {"error": "invalid_arguments"}
        return apply_workflow_recovery(arguments["recovery_ref"])
    return {"error": "unknown_tool", "tool_name": name}


if __name__ == "__main__":
    print(json.dumps(get_job_status("job_demo_001"), ensure_ascii=False, indent=2))
