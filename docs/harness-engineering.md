# Harness Engineering

## 为什么需要 Harness

模型负责理解请求和选择下一步，Harness 负责约束任务边界、工具权限、角色交接和失败恢复。这样每次运行都能回答四个问题。

1. 任务允许哪些角色和工具。
2. 当前角色交给下一个角色的是什么引用。
3. 运行是否泄露私有 truth 或原始进程输出。
4. 失败后最多重试几次，下一步是否有明确理由。

## 运行契约

`TaskSpec` 定义 `scenario_id`、允许的角色、允许的工具、最大修复次数和工具调用预算。`HarnessState` 记录运行 ID、工具计数、交接 ID 和事件。

[公开 Python 入口](../agent/multi_agent.py) 用 `only_tools` 给每个角色分配工具，`run_role` 在派发前再次检查工具名。默认每个角色最多请求模型 3 轮，一轮可提出多次工具调用。[Repairer](../agent/repairer.py) 默认最多恢复 2 次，环境变量 `UAV_MAX_REPAIR_ATTEMPTS` 的有效范围为 0 至 3。

[任务契约](../harness/contracts.py) 另设全局工具预算，默认 24 次。调用方需要在派发前调用 `HarnessState.record_tool_call`，它会检查工具名并在超额时抛出 `tool_budget_exhausted`。公开入口未统一接入该计数器，所以角色轮数和全局调用次数要分开看。

## 交接信封

`HandoffEnvelope` 使用 `handoff.v1`。它包含 `run_id`、起止角色、状态、`artifact_ref`、`evidence_refs` 和公开摘要。它不携带完整 prompt、私有 truth、API key 或原始 stdout。

允许的主路径是：

```text
planner -> executor -> diagnoser -> verifier
```

## 失败后从哪里继续

[LangGraph 状态图](../agent/langgraph_workflow.py) 的默认节点用于验证流程。可向 `build_workflow(nodes)` 传入角色函数。Verifier 通过时结束，未通过时进入 Repairer。条件边把 `replan` 路由到 Planner，把 `retry_tool` 路由到 Executor，把 `retry_diagnosis` 路由到 Diagnoser。图中没有为 `requery_rag` 单设回边，未匹配的动作会结束。自定义节点需要自行执行恢复预算检查。

[多角色脚本](../scripts/run_multi_agent.py) 调用 Python 编排。某一阶段缺少所需引用或观测校验失败时，流程把失败阶段和错误码交给 Repairer。允许继续的动作均由 `rerun_after_repair` 从 Planner 重新校验计划。恢复工具确认动作有效后，重跑也必须通过，才能记为 `repaired`。恢复只处理工作流，不改变模拟故障。

## 轨迹回放

轨迹保存为 JSON 后，可以离线重放规则检查：

```python
from harness.replay import load_and_evaluate

print(load_and_evaluate("runs/public_trace.json"))
```

[`evaluate_trace`](../harness/evaluator.py) 检查 `run_id`、四个主角色是否齐全、交接记录和敏感字段名。它不重建调用时序，也不重新计算工具和修复预算。诊断是否正确需要单独评测。
