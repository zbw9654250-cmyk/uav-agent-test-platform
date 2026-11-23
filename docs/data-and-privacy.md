# 数据和隐私边界

公开示例只包含计划、公开观测、指标和证据引用。隐藏故障真值、私有路径、原始 stdout、完整运行轨迹、模型权重和内部评审数据不进入 Agent 上下文，也不进入公开仓库。

最新的 Mixed120 是评测和消融数据集，不是训练集。它包含 120 个合成案例，其中 60 个单故障案例和 60 个多故障案例。发布副本只包含每个案例的公开任务文件和观测文件，以及经过脱敏的相对路径 manifest。

微调数据单独记录在 [`sft/README.md`](../sft/README.md)。实际训练绑定是混合来源的 `agent_dataset_isolated_v1`，离线 train/validation/test 分别为 15,040、5,311、5,438 条。`G3_simulation_sft_v2` 的 7,824 条记录仍是候选合成构建，`human_approved=0`、`training_eligible=0`，不能与实际训练输入混称。完整 messages、records、历史模型输出和候选包 private answers 不进入公开仓库。

评测真值、故障事件标签、逐例模型输出、原始运行日志、RAG 快照和内部评审记录留在评测环境。发布副本中的 `results/aggregate_summary.json` 只保留聚合指标，不足以反推出单个案例的隐藏真值。不要把本机 `runs/`、`data/`、`datasets/` 或仿真运行时目录直接复制到 GitHub。
