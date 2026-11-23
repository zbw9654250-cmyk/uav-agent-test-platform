"""Minimal multi-agent uav-simulation entrypoint using the same model endpoint.

Each role owns a separate message history. Roles exchange only structured
references and public tool results; the API key and endpoint are shared.
"""
from __future__ import annotations

import json
import os
import pathlib
import time
import argparse
import sys
import urllib.error
import urllib.request
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
try:
    from .tool_registry import _public_plan_from_scenario, NORMAL_SCENARIO
    from .repairer import Repairer, sanitize_public_detail
except ImportError:
    from tool_registry import _public_plan_from_scenario, NORMAL_SCENARIO
    from repairer import Repairer, sanitize_public_detail
from mcp_layer.registry import MCP_TOOLS, call_tool
from mcp_layer.client import client as transport_client
from agent.model_runtime import chat_template_kwargs
from agent.handoff_protocol import create_handoff, new_run_id


def dispatch_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Keep tests on the local registry while allowing HTTP transport in production."""
    if getattr(transport_client, "transport", "local") == "local":
        return call_tool(name, arguments)
    return transport_client.call_tool(name, arguments)


def repair_attempt_limit() -> int:
    """Return a small, bounded repair budget configured for this run."""
    try:
        value = int(os.environ.get("UAV_MAX_REPAIR_ATTEMPTS", "2"))
    except ValueError:
        value = 2
    return max(0, min(value, 3))


def call_model(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {"model": os.environ["UAV_LLM_MODEL"], "messages": messages,
               "temperature": 0, "max_tokens": 512}
    template_kwargs = chat_template_kwargs()
    if template_kwargs:
        payload["chat_template_kwargs"] = template_kwargs
    # OpenAI-compatible servers reject tools=[]; Verifier is intentionally a text-only role.
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    req = urllib.request.Request(
        os.environ["UAV_LLM_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode(), method="POST",
        headers={"Authorization": "Bearer " + os.environ["UAV_LLM_API_KEY"],
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"model HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}")
    except urllib.error.URLError as exc:
        base = os.environ.get("UAV_LLM_BASE_URL", "<unset>")
        raise RuntimeError(
            f"无法连接模型接口 {base}。请先启动 Qwen3-4B OpenAI 兼容服务，"
            f"并确认该地址在当前 WSL 中可访问；原始错误：{exc.reason}"
        ) from exc


def only_tools(names: set[str]) -> list[dict[str, Any]]:
    return [x for x in MCP_TOOLS if x["function"]["name"] in names]


def run_role(role: str, system: str, user: str, tools: list[dict[str, Any]], limit: int = 3) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": system},
                                      {"role": "user", "content": user}]
    events: list[dict[str, Any]] = []
    allowed = {item["function"]["name"] for item in tools}
    for _ in range(limit):
        response = call_model(messages, tools)
        msg = response["choices"][0]["message"]
        assistant = {"role": "assistant", "content": msg.get("content") or ""}
        calls = msg.get("tool_calls") or []
        if calls:
            assistant["tool_calls"] = calls
        messages.append(assistant)
        events.append(assistant)
        if not calls:
            return {"role": role, "final": msg.get("content") or "", "events": events}
        for call in calls:
            try:
                name = call["function"]["name"]
                if name not in allowed:
                    result = {"error": "role_tool_forbidden", "role": role,
                              "tool_name": name, "allowed_tools": sorted(allowed)}
                else:
                    args = json.loads(call["function"]["arguments"])
                    result = dispatch_tool(name, args)
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                result = {"error": "malformed_tool_call", "detail": str(exc)}
            tool_msg = {"role": "tool", "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False)}
            messages.append(tool_msg)
            events.append(tool_msg)
    return {"role": role, "final": "TOOL_LOOP_LIMIT", "events": events}


def tool_result(role_trace: dict[str, Any], key: str) -> dict[str, Any] | None:
    for event in role_trace.get("events", []):
        if event.get("role") == "tool":
            try:
                value = json.loads(event.get("content", "{}"))
            except json.JSONDecodeError:
                continue
            if key in value:
                return value
    return None


def classify_intent(request_text: str) -> dict[str, Any]:
    """Conservative first gate: unrelated requests never reach a tool-enabled role."""
    text = str(request_text or "").lower()
    markers = ("g3", "rascal", "rc2", "uav", "无人机", "舵", "升降", "地面测试",
               "地面仿真", "ground test", "elevator", "simulation", "仿真")
    if not any(marker in text for marker in markers):
        return {"label": "unrelated", "code": "INTENT_UNRELATED"}
    return {"label": "uav_simulation_ground_test", "code": "INTENT_UAV_SIMULATION_GROUND_TEST"}


def verify_public_observation(observation: dict[str, Any]) -> dict[str, Any]:
    required = {"observation_ref", "job_ref", "units", "sample_count", "metrics", "privacy"}
    missing = sorted(required - set(observation))
    metrics = observation.get("metrics", {}) if isinstance(observation.get("metrics"), dict) else {}
    metric_required = {"samples", "tracking_rmse_rad", "tracking_mae_rad",
                       "max_abs_tracking_error_rad", "measured_angle_span_rad"}
    missing_metrics = sorted(metric_required - set(metrics))
    privacy = str(observation.get("privacy", ""))
    private_markers = ("truth", "fault label", "private path", "raw stdout", "api key")
    private_found = [x for x in private_markers if x in privacy.lower() and not privacy.lower().startswith("public observations only")]
    valid = not missing and not missing_metrics and not private_found and observation.get("sample_count", 0) > 0
    return {"valid": valid, "missing": missing, "missing_metrics": missing_metrics,
            "private_markers": private_found}


def recover_workflow_failure(stage: str, error_code: str, details: str = "") -> dict[str, Any]:
    """Compatibility wrapper for callers that only need a planned recovery."""
    recovery = Repairer(dispatch_tool, max_attempts=1).recover(stage, error_code, details)
    first = recovery.get("trace", [{}])[0]
    result = first.get("mcp_result") or {}
    return {
        "repairer": {"role": "repairer", "final": recovery.get("status", "unknown"),
                     "events": [{"role": "tool", "name": "repair_workflow_failure",
                                 "content": json.dumps(result, ensure_ascii=False)}]},
        "mcp_repair": result,
        "recovery": recovery,
    }


DEFAULT_REQUEST = (
    "请对 Rascal 飞机执行一次未解锁、最低油门、MANUAL 模式的地面升降舵测试。"
    "按登记的多阶段 RC2 测试规程执行，读取公开观测并给出 JSON 证据报告。"
    "不要猜测隐藏故障真值，也不要声称执行了未返回的修复。"
)


def _pipeline_failure(user_request: str, intent: dict[str, Any], stage: str,
                      error_code: str, details: str, rag: dict[str, Any],
                      roles: dict[str, Any], handoff: dict[str, Any], message: str,
                      run_id: str | None = None) -> dict[str, Any]:
    trace_id = run_id or new_run_id()
    return {
        "ok": False,
        "failure": {"stage": stage, "error_code": error_code,
                     "details": sanitize_public_detail(details)},
        "result": {"run_id": trace_id, "started_at": time.time(), "request_text": user_request, "intent": intent,
                   "rag": rag, "roles": roles, "handoff": handoff,
                   "handoff_events": _handoff_events(trace_id, handoff), "final": message},
    }


def _recovery_trace_for_result(recovery: dict[str, Any]) -> dict[str, Any]:
    """Remove nested pipeline objects that would point back to the result.

    ``Repairer.recover`` keeps the full rerun pipeline for orchestration.  The
    rerun pipeline's ``result`` is also the object returned by ``run``; placing
    that object under ``workflow_recovery`` would create a JSON cycle when the
    trace is written.  Keep the public recovery metadata and a compact rerun
    summary while leaving role results at the top level.
    """
    if not isinstance(recovery, dict):
        return {}
    safe = dict(recovery)
    for key in ("rerun", "last_rerun"):
        value = safe.get(key)
        if not isinstance(value, dict):
            continue
        item = dict(value)
        pipeline = item.pop("pipeline", None)
        if isinstance(pipeline, dict):
            pipeline_result = pipeline.get("result")
            summary: dict[str, Any] = {
                "ok": pipeline.get("ok"),
                "failure": pipeline.get("failure"),
                "has_result": isinstance(pipeline_result, dict),
            }
            if isinstance(pipeline_result, dict):
                summary["final"] = pipeline_result.get("final")
            item["pipeline_summary"] = summary
        safe[key] = item
    return safe


def _handoff_events(run_id: str, handoff: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for from_role, to_role, key, ref_key in (
        ("planner", "executor", "plan", "plan_ref"),
        ("executor", "diagnoser", "job", "job_ref"),
        ("diagnoser", "verifier", "diagnosis", "diagnosis_ref"),
    ):
        artifact = handoff.get(key, {})
        if isinstance(artifact, dict) and artifact.get(ref_key):
            evidence_refs = []
            if artifact.get("observation_ref"):
                evidence_refs.append(str(artifact["observation_ref"]))
            events.append(create_handoff(
                run_id=run_id, from_role=from_role, to_role=to_role,
                status="ready", artifact_ref=str(artifact[ref_key]),
                evidence_refs=evidence_refs,
                public_summary={"stage": key, "reference_type": ref_key},
            ).as_dict())
    return events


def _run_pipeline_once(user_request: str) -> dict[str, Any]:
    """Run one bounded Planner→Executor→Diagnoser→Verifier attempt."""
    run_id = new_run_id()
    intent = classify_intent(user_request)
    if intent["label"] == "unrelated":
        return {"ok": True, "result": {
            "run_id": run_id, "started_at": time.time(), "request_text": user_request, "intent": intent,
            "roles": {}, "handoff": {}, "handoff_events": [],
            "final": "INTENT_UNRELATED: 当前请求与 uav-simulation 地面测试无关，未调用仿真或工具.",
        }}

    scenario = json.loads(NORMAL_SCENARIO.read_text(encoding="utf-8"))
    registered_plan = _public_plan_from_scenario(scenario)
    planner_rag = dispatch_tool("retrieve_public_knowledge", {
        "query": user_request, "role": "planner",
        "scenario_id": "g3_ground_multilevel_v1", "top_k": 4,
    })
    planner_prompt = (
        user_request + "\n\n"
        "本次验证只能使用下面这份本地登记的公开计划。请将 public_plan 原样提交给 "
        "validate_test_plan，不要改名、增删字段或自行概括：\n" +
        json.dumps(registered_plan, ensure_ascii=False) +
        "\n\nRAG 公开证据（仅作资料，不能替代代码校验）：\n" +
        json.dumps(planner_rag, ensure_ascii=False)
    )
    if "[recovery" in user_request.lower():
        planner_prompt += ("\n\n恢复上下文：这是一次新的公开重规划。请重新调用 validate_test_plan，"
                           "并把工具返回的 plan_ref 作为后续唯一引用；不要沿用旧引用。")
    planner = run_role(
        "planner",
        "你是 Planner。只负责校验本地登记的公开测试计划，并调用 validate_test_plan。不要运行仿真。",
        planner_prompt, only_tools({"validate_test_plan"}))
    plan = tool_result(planner, "plan_ref") or {}
    if "plan_ref" not in plan:
        return _pipeline_failure(
            user_request, intent, "planner", "PLAN_REF_MISSING", planner.get("final", ""),
            {"planner": planner_rag}, {"planner": planner}, {"plan": plan},
            "PLANNER_FAILED: 未获得有效 plan_ref，Repairer 将尝试受限恢复。", run_id=run_id)

    executor = run_role(
        "executor",
        "你是 Executor。只根据 plan_ref 调用 run_ground_test，不查看或猜测私有真值。"
        "必须逐字符复制工具返回的 plan_ref；工具失败时使用返回的 expected_plan_ref 原样重试。",
        json.dumps(plan, ensure_ascii=False), only_tools({"run_ground_test"}))
    job = tool_result(executor, "job_ref") or {}
    if "job_ref" not in job:
        return _pipeline_failure(
            user_request, intent, "executor", "JOB_REF_MISSING", executor.get("final", ""),
            {"planner": planner_rag}, {"planner": planner, "executor": executor},
            {"plan": plan, "job": job},
            "EXECUTOR_FAILED: 未获得有效 job_ref，Repairer 将尝试受限恢复。", run_id=run_id)

    diagnoser_rag = dispatch_tool("retrieve_public_knowledge", {
        "query": "tracking_rmse_rad tracking_mae_rad 公开观测字段和指标含义",
        "role": "diagnoser", "scenario_id": "g3_ground_multilevel_v1", "top_k": 4,
    })
    diagnoser = run_role(
        "diagnoser",
        "你是 Diagnoser。必须先调用 get_public_observations，再调用 diagnose_simulated_fault。"
        "只能根据公开观测给出故障类型候选和不确定性，不得读取或猜测隐藏 truth。",
        json.dumps({"job": job, "rag": diagnoser_rag}, ensure_ascii=False),
        only_tools({"get_public_observations", "diagnose_simulated_fault"}))
    observation = tool_result(diagnoser, "observation_ref") or {}
    if "observation_ref" not in observation:
        return _pipeline_failure(
            user_request, intent, "diagnoser", "OBSERVATION_REF_MISSING", diagnoser.get("final", ""),
            {"planner": planner_rag, "diagnoser": diagnoser_rag},
            {"planner": planner, "executor": executor, "diagnoser": diagnoser},
            {"plan": plan, "job": job, "observation": observation},
            "DIAGNOSER_FAILED: 未获得有效 observation_ref，Repairer 将尝试受限恢复。", run_id=run_id)
    diagnosis = tool_result(diagnoser, "diagnosis_ref") or {}
    if "diagnosis_ref" not in diagnosis:
        return _pipeline_failure(
            user_request, intent, "diagnoser", "DIAGNOSIS_REF_MISSING", diagnoser.get("final", ""),
            {"planner": planner_rag, "diagnoser": diagnoser_rag},
            {"planner": planner, "executor": executor, "diagnoser": diagnoser},
            {"plan": plan, "job": job, "observation": observation},
            "DIAGNOSER_FAILED: 未获得有效 diagnosis_ref，Repairer 将尝试受限恢复。", run_id=run_id)

    verification = verify_public_observation(observation)
    if not verification.get("valid"):
        return _pipeline_failure(
            user_request, intent, "verifier", "VERIFICATION_FAILED", json.dumps(verification, ensure_ascii=False),
            {"planner": planner_rag, "diagnoser": diagnoser_rag},
            {"planner": planner, "executor": executor, "diagnoser": diagnoser},
            {"plan": plan, "job": job, "observation": observation, "diagnosis": diagnosis},
            "VERIFIER_FAILED: 公开观测未通过代码校验，Repairer 将尝试受限恢复。", run_id=run_id)

    verifier_rag = dispatch_tool("retrieve_public_knowledge", {
        "query": "observation_ref job_ref units metrics privacy 公开报告字段",
        "role": "verifier", "scenario_id": "g3_ground_multilevel_v1", "top_k": 4,
    })
    verifier = run_role(
        "verifier",
        "你是 Verifier。只根据公开观测摘要检查报告字段，不声称执行修复或读取私有真值。",
        json.dumps({"observation": observation, "diagnosis": diagnosis,
                    "code_verification": verification, "rag": verifier_rag}, ensure_ascii=False), [])
    handoff_data = {"plan": plan, "job": job, "observation": observation, "diagnosis": diagnosis}
    handoff_events = _handoff_events(run_id, handoff_data)
    return {"ok": True, "result": {
        "run_id": run_id, "started_at": time.time(), "request_text": user_request, "intent": intent,
        "rag": {"planner": planner_rag, "diagnoser": diagnoser_rag, "verifier": verifier_rag},
        "code_verification": verification, "roles": {
            "planner": planner, "executor": executor,
            "diagnoser": diagnoser, "verifier": verifier,
        }, "handoff": handoff_data, "handoff_events": handoff_events,
        "final": verifier.get("final", ""),
    }}


def run(user_request: str | None = None) -> dict[str, Any]:
    if user_request is None:
        user_request = input("请输入本次多 Agent 测试指令：").strip()
    if not user_request:
        user_request = DEFAULT_REQUEST

    pipeline = _run_pipeline_once(user_request)
    if pipeline.get("ok"):
        result = pipeline["result"]
        # Repairer is conditional: a clean Planner→Executor→Diagnoser→Verifier
        # pass needs no recovery action.  Keep an explicit no-op record so the
        # five-role contract remains visible in every persisted trace and can
        # be distinguished from a run that forgot to invoke the role.
        result.setdefault("roles", {})["repairer"] = {
            "role": "repairer", "final": "not_needed", "events": [],
        }
        result["workflow_recovery"] = {
            "status": "not_needed", "attempts": 0, "trace": [],
            "reason": "NO_WORKFLOW_FAILURE",
        }
        result["repairer_status"] = "not_needed"
        return result

    failure = pipeline["failure"]
    repairer = Repairer(dispatch_tool, max_attempts=repair_attempt_limit())

    def rerun_after_repair(action: str, attempt: int) -> dict[str, Any]:
        # Re-enter the registered pipeline for every non-stop action. This
        # re-queries the role-appropriate RAG, revalidates the exact plan, and
        # re-runs only registered tools; the budget prevents an infinite loop.
        rerun_request = (user_request +
                         f"\n[recovery attempt={attempt} action={action}] "
                         "请重新进入完整 Planner→Executor→Diagnoser→Verifier 流程，"
                         "重新生成并校验公开 plan_ref；不要复用失败轮次的引用。")
        rerun = _run_pipeline_once(rerun_request)
        return {
            "verified": bool(rerun.get("ok")),
            "status": "succeeded" if rerun.get("ok") else "failed",
            "action": action,
            "attempt": attempt,
            "pipeline": rerun,
            "failure": rerun.get("failure"),
        }

    recovery = repairer.recover(
        failure["stage"], failure["error_code"], failure.get("details", ""),
        rerun=rerun_after_repair,
    )
    if recovery.get("status") == "repaired":
        rerun = recovery.get("rerun", {}).get("pipeline", {})
        result = rerun.get("result", pipeline["result"])
        result.setdefault("roles", {})["repairer"] = {
            "role": "repairer", "final": recovery.get("status"),
            "events": recovery.get("trace", []),
        }
        result["workflow_recovery"] = _recovery_trace_for_result(recovery)
        result["repairer_status"] = "repaired"
        return result

    last = recovery.get("last_rerun") or {}
    last_pipeline = last.get("pipeline") if isinstance(last, dict) else None
    result = (last_pipeline or pipeline).get("result", pipeline["result"])
    result.setdefault("roles", {})["repairer"] = {
        "role": "repairer", "final": recovery.get("status", "failed"),
        "events": recovery.get("trace", []),
    }
    result["workflow_recovery"] = _recovery_trace_for_result(recovery)
    result["repairer_status"] = recovery.get("status", "failed")
    result["final"] = (result.get("final", "") +
                        " Repairer 未在限定次数内完成公开结果复核，已安全停止。")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="交互式多 Agent uav-simulation 完整流程验证")
    parser.add_argument("--request", help="直接提供自然语言请求；省略时进入交互输入")
    args = parser.parse_args()
    result = run(args.request)
    out = pathlib.Path(__file__).resolve().parents[1] / "runs" / "multi_agent"
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    trace_path = out / f"multi_agent_run_{stamp}.json"
    trace_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(result.get("final", ""))
    print(f"TRACE_PATH={trace_path}")
