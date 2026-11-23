---
doc_id: g3_ground_multilevel_v1
version: "2.0.0"
title: Rascal 未解锁 MANUAL 地面升降舵测试
kind: test_procedure
domain: g3
language: zh-CN
sensitivity: public
allowed_roles: [planner, diagnoser, verifier, repairer]
source_type: repository
source_ref: rag/structured/scenario_catalog.json
authority: explanatory
effective_from: "2026-09-20"
tags: [Rascal, RC2, MANUAL, elevator, public_recipe, online_replay]
---

# 公开计划模板

这是 G3 的公开计划模板：Rascal、未解锁、最低油门、MANUAL 模式、RC2 升降舵跟踪。模板
约束和阶段用于生成 `public_plan`，不携带任何 episode 的故障标签。正式在线验证中，
Executor 使用 `replay_ground_test` 读取已完成 episode 的公开结果；通用仿真模式才使用
`run_ground_test` 启动登记的仿真。两者都只产生公开观测，不代表真实硬件测量。

# 公开约束

- `armed` 必须为 `false`。
- `mode` 必须为 `MANUAL`。
- `throttle` 必须为 `minimum`。
- 控制通道为 `RC2`。
- `encoder_rate_hz` 为 `20`（单位为 Hz）。
- 计划必须满足上述字段约束，不能由模型自行改写车辆、模式、通道或采样率。
  在线回放时，`public/task.json` 提供的当前 episode 阶段列表具有最高优先级；
  下面的六阶段内容只是通用知识库示例，不能替换或覆盖 task.json 的阶段。

# 阶段

通用场景目录中的示例阶段为 `neutral_before`、`step_01` 至 `step_06`、
`neutral_after`。这些阶段是公开计划示例，不是故障标签。在线回放必须原样使用
当前 `public/task.json` 的 `phases`，即使其阶段数量或 PWM 与通用示例不同。

# 公开输出

公开输出包括跟踪 RMSE、MAE、最大绝对误差、测量角跨度、采样数量、时间范围、少量采样点
和从公开采样派生的诊断特征。通用仿真摘要可以额外提供命令范围和测量范围。

# 限制

该流程是地面仿真或公开回放验证。不得把质量检查通过解释为真实飞机诊断成功，不得推断
隐藏故障标签、truth 或未返回的修复。公开模板中的 `recipe_variant` 只描述计划，不代表
当前 episode 的标签。

