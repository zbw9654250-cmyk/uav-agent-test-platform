---
doc_id: multi_agent_roles
version: "2.1.0"
title: UAV Agent 多角色职责边界
kind: workflow
domain: agent
language: zh-CN
sensitivity: public
allowed_roles: [planner, diagnoser, verifier, repairer]
source_type: repository
source_ref: evaluation/ablation_v2/runner.py; evaluation/ablation_v2/modules.py
authority: explanatory
effective_from: "2026-09-20"
tags: [planner, executor, diagnoser, verifier, repairer, handoff, recovery, mcp, online_replay]
---

# 运行模式

本知识库同时描述两个明确分开的运行模式：

- 通用仿真模式：`validate_test_plan` → `run_ground_test` → `get_public_observations` →
  `diagnose_simulated_fault`。`run_ground_test` 由本地 Executor 启动已登记的仿真。
- 正式在线验证回放模式：`validate_test_plan` → `replay_ground_test` →
  `get_replay_public_observations` → `diagnose_replay_fault`。回放工具只读取指定 episode
  的公开任务和公开观测，不重新启动仿真，也不把服务器 truth 或历史参考轨迹发送给模型。

两种模式共享公开计划字段和跨角色引用格式，但工具名、返回字段和失败码不能混用。

# Planner

识别请求意图，生成完整的公开 `public_plan`，再调用 `validate_test_plan`。只有工具返回的
`plan_ref` 才能交给后续角色。计划只能使用公开场景约束，不得写入 episode 标签、truth、
私有路径、shell 命令或原始日志。无关请求必须拒绝或要求澄清，不得触发仿真或回放。

# Executor

通用仿真模式只接收并逐字符复制 `plan_ref`，调用 `run_ground_test`。正式在线回放模式同时
接收并逐字符复制 `plan_ref` 和公开的 `episode_id`，调用 `replay_ground_test`。Executor 不
读取 RAG 文本来构造命令或路径；回放工具失败时必须使用返回的
`expected_plan_ref`、`expected_episode_id` 原样重试，不能自行重算引用。

# Diagnoser

先用对应模式的公开观测工具取得结构化观测，再调用对应的诊断工具。当前 v2 正式回放的诊断
工具只返回公开统计证据，不返回固定故障标签。Diagnoser 的最终JSON必须包含
`case_primary_fault`、`job_ref`、`observation_ref`、`evidence_refs` 和 `events`；每个事件必须
包含 `event_id`、`primary_fault`、`candidate_faults`、`decision`、`state`、`start_s`、`end_s`
和 `evidence_refs`。`normal`只能用于 `case_primary_fault`，不能作为事件故障类型。候选故障名
只是公开指标筛查枚举，不是当前 episode 的标签。Diagnoser 不得访问或推断 truth。

# Verifier

Verifier 检查 `observation_ref`、`job_ref`、单位、样本数、指标值、采样点、公开诊断特征、
证据引用和隐私字段，并确认引用属于当前回放。最终报告必须保留
`case_primary_fault`、`job_ref`、`observation_ref`、`evidence_refs` 和 `events`，事件数量最多4个，
区间必须为正长度并位于当前前缀内。最终通过必须由代码 schema 校验支持，检索文字不能替代
程序校验。

# Repairer

Repairer 只处理工作流和交接失败，不处理真实设备故障，也不读取隐藏 truth。它必须先通过 MCP
记录 `stage`、`error_code` 和截断后的公开详情，再从登记动作中选择一个：`retry_tool`、
`requery_rag`、`replan` 或 `stop_and_report`。引用不匹配属于交接失败；模型输出语义错误不能
通过 Repairer 伪造为成功。每次重试或重新规划都必须重新进入登记的
Planner/Executor/Diagnoser/Verifier 流程，重新校验公开引用和公开观测；达到修复预算、
恢复验证失败或发现越权输入时必须停止并报告。

Repairer 的恢复记录至少包含 `failure_ref`、`recovery_ref`、`action`、`attempt`、
`verification` 和 `postcondition`。它不能接收 shell、绝对路径、API key、私有 truth 或原始
仿真输出，也不能修改仿真文件或真实设备。

# MCP 工具边界

Planner 只能提交 `validate_test_plan`；通用 Executor 只能提交 `run_ground_test`，回放 Executor
只能提交 `replay_ground_test`；通用 Diagnoser 只能读取 `get_public_observations` 并调用
`diagnose_simulated_fault`，回放 Diagnoser 只能读取 `get_replay_public_observations` 并调用
`diagnose_replay_fault`。Verifier 主要依赖代码校验。RAG 检索由编排器通过
`retrieve_public_knowledge` 完成，并按角色 ACL 注入。Repairer 可调用
`repair_workflow_failure` 和 `verify_workflow_recovery`，恢复动作由 MCP Registry 统一记录、
应用和验证。

# 跨角色传递

跨角色只能传递 `plan_ref`、`episode_id`、`job_ref`、`observation_ref`、`diagnosis_ref`、
`retrieval_ref`、`evidence_id`、`evidence_refs`、`failure_ref`、`recovery_ref` 和公开结构化
结果，不传递完整消息历史、truth、私有路径、API key 或原始 stdout。RAG 的 `evidence_id`
用于引用知识片段；观测的 `observation_ref` 和 `evidence_refs` 用于引用当前公开回放。
