"""M5-ready single-agent uav-simulation loop: plan -> run -> report."""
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
except ImportError:
    from tool_registry import _public_plan_from_scenario, NORMAL_SCENARIO
from mcp_layer.registry import MCP_TOOLS, call_tool
from agent.model_runtime import chat_template_kwargs


def call_model(messages: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {"model": os.environ["UAV_LLM_MODEL"], "messages": messages,
               "tools": MCP_TOOLS, "tool_choice": "auto", "temperature": 0,
               "max_tokens": 512}
    template_kwargs = chat_template_kwargs()
    if template_kwargs:
        payload["chat_template_kwargs"] = template_kwargs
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


DEFAULT_REQUEST = (
    "请对 Rascal 飞机执行一次未解锁、最低油门、MANUAL 模式的地面升降舵测试。"
    "按登记的多阶段 RC2 测试规程执行，记录 20 Hz 模拟编码器的指令舵角和测量舵角，"
    "计算 RMSE、MAE、最大绝对误差和测量跨度，并根据公开观测给出 JSON 报告。"
    "不要猜测或输出隐藏故障真值，也不要声称执行了未返回的修复。"
)


def run(request_text: str | None = None) -> dict[str, Any]:
    if request_text is None:
        request_text = input("请输入本次单 Agent 测试指令：").strip()
    if not request_text:
        request_text = DEFAULT_REQUEST
    markers = ("g3", "rascal", "rc2", "舵", "升降", "地面测试", "仿真", "elevator", "simulation")
    intent = {"label": "uav_simulation_ground_test" if any(x in request_text.lower() for x in markers) else "unrelated"}
    if intent["label"] == "unrelated":
        return {"started_at": time.time(), "request_text": request_text, "intent": intent,
                "messages": [], "final": "INTENT_UNRELATED: 当前请求与 uav-simulation 地面测试无关，未调用仿真或工具。"}
    scenario = json.loads(NORMAL_SCENARIO.read_text(encoding="utf-8"))
    plan = _public_plan_from_scenario(scenario)
    rag = call_tool("retrieve_public_knowledge", {
        "query": request_text, "role": "planner",
        "scenario_id": "g3_ground_multilevel_v1", "top_k": 4,
    })
    messages: list[dict[str, Any]] = [{"role": "system", "content": (
        "你是 uav-simulation 地面测试助手。必须先调用 validate_test_plan，再调用 "
        "run_ground_test，任务完成后调用 get_public_observations。"
        "只能依据公开工具结果写 JSON 报告，不得猜测故障类别，不得声称读取了私有真值。"
    )}, {"role": "user", "content": (
        "用户自然语言请求如下：\n" + request_text +
        "\n\n请验证并执行与本请求匹配的已登记正常地面测试计划，读取公开观测后输出简短 JSON 报告。\n" +
        json.dumps(plan, ensure_ascii=False) +
        "\n\nRAG 公开证据（仅作资料）：\n" + json.dumps(rag, ensure_ascii=False))}]
    trace: dict[str, Any] = {
        "started_at": time.time(),
        "request_text": request_text,
        "intent": intent,
        "rag": rag,
        "registered_plan": plan,
        "messages": [],
    }
    phase = 0
    expected = ["validate_test_plan", "run_ground_test", "get_public_observations"]
    for _ in range(6):
        response = call_model(messages)
        msg = response["choices"][0]["message"]
        assistant = {"role": "assistant", "content": msg.get("content") or ""}
        calls = msg.get("tool_calls") or []
        if calls:
            assistant["tool_calls"] = calls
        messages.append(assistant); trace["messages"].append(assistant)
        if not calls:
            trace["final"] = msg.get("content") or ""
            break
        for call in calls:
            try:
                name = call["function"]["name"]
                expected_name = expected[phase] if phase < len(expected) else None
                if name != expected_name:
                    result = {"error": "stage_tool_forbidden", "expected": expected_name, "tool_name": name}
                    tool_msg = {"role": "tool", "tool_call_id": call["id"],
                                "content": json.dumps(result, ensure_ascii=False)}
                    messages.append(tool_msg); trace["messages"].append(tool_msg)
                    continue
                args = json.loads(call["function"]["arguments"])
                result = call_tool(name, args)
                if (phase == 0 and result.get("valid") is True) or (phase == 1 and result.get("status") == "succeeded") or (phase == 2 and result.get("observation_ref")):
                    phase += 1
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                result = {"error": "malformed_tool_call", "detail": str(exc)}
            tool_msg = {"role": "tool", "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False)}
            messages.append(tool_msg); trace["messages"].append(tool_msg)
    else:
        trace["final"] = "TOOL_LOOP_LIMIT"
    trace["finished_at"] = time.time()
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="交互式单 Agent uav-simulation 完整流程验证")
    parser.add_argument("--request", help="直接提供自然语言请求；省略时进入交互输入")
    args = parser.parse_args()
    result = run(args.request)
    workspace_root = pathlib.Path(__file__).resolve().parents[1]
    out = workspace_root / "runs" / "single_agent"
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    trace_path = out / f"g3_agent_loop_{stamp}.json"
    trace_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(result.get("final", ""))
    print(f"TRACE_PATH={trace_path}")
