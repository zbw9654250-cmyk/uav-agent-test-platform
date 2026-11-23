---
doc_id: public_tool_contracts
version: "2.1.0"
title: UAV Agent 公开工具契约
kind: tool_contract
domain: agent
language: zh-CN
sensitivity: public
allowed_roles: [planner, diagnoser, verifier, repairer]
source_type: repository
source_ref: agent/tool_registry.py; scripts/run_online_validation.py
authority: schema
effective_from: "2026-09-20"
tags: [tool, plan_ref, episode_id, job_ref, observation_ref, replay]
---

# 计划校验

`validate_test_plan(public_plan)` 只接受公开结构化计划。成功返回 `valid=true` 和 `plan_ref`；
当前 v2 回放评估不要求也不生成 `plan_sha256`。模型不得把自然语言请求或自行生成的引用当作
已校验计划。

# 通用仿真工具

`run_ground_test(plan_ref)` 只能由通用 Executor 调用，返回 `status`、`job_ref`、
`public_ready`、`protocol_completed` 和 `simulation_calls`。`get_public_observations(job_ref)`
只能返回公开观测摘要；`diagnose_simulated_fault(job_ref)` 只能返回公开指标筛查候选。

# 正式在线回放工具

`replay_ground_test(plan_ref, episode_id)` 只读取已完成 episode 的公开任务和公开观测，
不重新仿真。成功返回 `status=replayed`、`job_ref` 和 `public_ready=true`。参数必须逐字符
复制 Planner 的 `plan_ref` 和公开 `episode_id`；若引用不匹配，工具返回
`expected_plan_ref`、`expected_episode_id`，Executor 只能原样重试。

`get_replay_public_observations(job_ref)` 返回：
`observation_ref`、`job_ref`、`units`、`sample_count`、`time_range_s`、`metrics`、
`sampled_observations`、`diagnostic_features` 和 `privacy`。指标键为 `samples`、
`tracking_rmse_rad`、`tracking_mae_rad`、`max_abs_tracking_error_rad`、
`measured_angle_span_rad`；诊断特征是从公开采样派生的筛查量。

`diagnose_replay_fault(job_ref)` 在当前 v2 回放评估中只返回公开统计证据，不返回固定故障标签。
返回包括 `status`、`job_ref`、`observation_ref`、`metrics`、`diagnostic_features`、
`evidence_refs` 和可选的 `window_evidence`。故障标签由 Diagnoser 根据公开证据推理，最终报告
必须使用 `case_primary_fault` 和 `events`；候选枚举不等于 evaluator-only 标签。

# Repairer 工具

Repairer 只能提交 `classify_workflow_failure`、`propose_workflow_recovery`、
`apply_workflow_recovery`、`repair_workflow_failure` 和 `verify_workflow_recovery`。恢复动作
只能是 `retry_tool`、`requery_rag`、`replan` 或 `stop_and_report`，且必须留下
`failure_ref`、`recovery_ref`、`action`、`verification` 和 `postcondition`。

# 引用和禁用输入

角色之间传递结构化引用和公开结果。原始 episode 路径、truth、私有路径、原始 stdout、
shell、API key 和完整消息历史不属于任何公开工具参数或返回协议。RAG 的 `evidence_id`
与当前观测的 `observation_ref` 是不同的引用类型，不能互换。
