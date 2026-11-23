# Harness Engineering

## 为什么需要 Harness

模型负责理解请求和选择下一步，Harness 负责约束任务边界、工具权限、角色交接和失败恢复。这样每次运行都能回答四个问题。

1. 任务允许哪些角色和工具。
2. 当前角色交给下一个角色的是什么引用。
3. 运行是否泄露私有 truth 或原始进程输出。
4. 失败后最多重试几次，下一步是否有明确理由。

## 运行契约

`TaskSpec` 定义 `scenario_id`、允许的角色、允许的工具、最大修复次数和工具调用预算。`HarnessState` 记录运行 ID、工具计数、交接 ID 和事件。

角色在进入工具调用前应通过策略检查。工具调用超过预算或不在角色白名单中会被拒绝。公开轨迹通过 `evaluate_trace` 检查角色顺序、交接边和私有字段。

## 交接信封

`HandoffEnvelope` 使用 `handoff.v1`。它包含 `run_id`、起止角色、状态、`artifact_ref`、`evidence_refs` 和公开摘要。它不携带完整 prompt、私有 truth、API key 或原始 stdout。

允许的主路径是：

```text
planner -> executor -> diagnoser -> verifier
```

失败恢复允许 Repairer 回到 Planner、Executor 或 Diagnoser。没有其他隐式跳转。

## 轨迹回放

轨迹保存为 JSON 后，可以离线重放规则检查：

```python
from harness.replay import load_and_evaluate

print(load_and_evaluate("runs/public_trace.json"))
```

目前的评测是确定性的结构检查。要加入业务指标，可以在 `public_evidence` 中挂接任务成功率、证据覆盖率、工具延迟和修复次数等公开字段。
