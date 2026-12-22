# 微调数据集

本目录只发布微调数据的可复核清单和格式示例。完整 JSONL 不放进 GitHub。

## 1. 实际使用的微调输入

当前六个模型的训练绑定是 `sft_agent_isolated_v1_train`。它来自 `agent_dataset_isolated_v1`，是一个混合来源的 ShareGPT agent corpus，不是单一的 G3 数据集。

| 分片 | 条数 | 用途 |
| --- | ---: | --- |
| train | 15,040 | SFT 训练输入 |
| validation | 5,311 | 离线验证 |
| test | 5,438 | 离线测试 |
| online_validation | 116 | 在线 checkpoint 选择，不进入 SFT |
| online_test | 114 | 在线最终测试，不进入 SFT |

实际 SFT 的离线训练、验证和测试合计 25,789 条。在线验证和在线测试合计 230 条，按照数据集指针中的策略排除在 SFT 之外。另有 346 条 G3 anomaly_detection 记录进入 quarantine，不在 active split 中。

训练记录使用 `messages` 数组，包含 `system`、`user`、`assistant` 和 `tool` 角色，部分消息带 `loss` 标记和 tool call。训练代码需要按模型 tokenizer 和 chat template 重新检查 loss mask，不能只按 JSON 行数判断可训练性。

### 来源构成

| 来源 | train | validation | test |
| --- | ---: | ---: | ---: |
| G3 | 5,488 | 999 | 991 |
| G3_online_agent_replay | 939 | 0 | 0 |
| ToolACE | 3,092 | 1,066 | 1,117 |
| AgentRefine | 4,939 | 3,213 | 3,149 |
| MAST | 582 | 33 | 181 |

G3 的任务类型覆盖需求解析、场景生成、指标计算、异常检测和故障诊断。G3_online_agent_replay 是训练分片中的历史 Agent 回放记录。另有 116 条在线验证和 114 条在线测试任务的历史参考记录，均排除在训练输入之外。

## 2. 合成数据候选构建

`G3_simulation_sft_v2` 保存原始候选，最终微调使用上文列出的分组处理版本。它从 2,445 个源 episode 生成 7,824 条候选，按 train/validation/test 分为 6,256/784/784 条，包含五类任务。

| 候选任务 | 条数 |
| --- | ---: |
| requirement_parsing | 489 |
| scenario_generation | 489 |
| metric_calculation | 2,445 |
| anomaly_detection | 2,445 |
| fault_diagnosis | 1,956 |

该构建自动检查通过，诊断状态有 1,934 个声明模型内唯一值和 22 个歧义值。它使用 5 个手工设计的序列族和参数变体。当前 `human_approved=0`、`training_eligible=0`，这两个字段记录原始审核状态。它们不能说明某条记录经后续处理后被分到了哪里。

### 从原始候选到最终样本

以一组地面测试规程为例，需求解析和场景生成各出一道题。该组有正常、偏置、卡滞、饱和、行程增益损失五次仿真，每次都出指标计算和异常检测两道题。四次异常仿真各再出一道诊断题。每组共 16 条，489 组共 7,824 条。

按归档中的原样本 ID 和内容摘要逐条核对，全部 7,824 条都能追溯到最终分片或隔离区。处理过程包括压缩证据、按物理场景重新分组，以及隔离跨分片重复的异常检测题。最终去向如下。

| 去向 | G3 条数 | 用途 |
| --- | ---: | --- |
| 训练 | 5,488 | 343 组，每组 16 条，计入上表的 15,040 条训练样本 |
| 验证 | 999 | 离线验证 |
| 测试 | 991 | 离线测试 |
| 隔离 | 346 | 不参与训练或评测 |

原始候选数和上方的 G3 统计描述同一批数据在不同处理阶段的数量，不能相加。进入训练分片也不代表样本通过了人工审核。公开清单可核对总数，逐条溯源需要本地归档。

## 3. 数据隔离和发布边界

不同有效分片之间没有重复的完整消息和样本 ID。训练、验证、测试三折之间没有共享物理回合、物理组或在线公开计划。分片内部仍有重复消息。数据包中的在线记录来自历史回放。[模型选型实验](../docs/benchmark.md) 还包括重新执行仿真的评测，需区分数据来源和评测运行方式。离线 validation 与 online_validation 共享 validation 场景组，离线 test 与 online_test 共享 test 场景组。六个模型的 tokenizer、模板和 loss mask 还需要逐模型复核。

完整 messages 和 records 约 362 MB，并包含历史轨迹、模型输出和第三方来源材料。候选包的 private answers 和 human review 也不公开。因此本仓库只保存 [`manifest.public.json`](manifest.public.json) 和一个脱敏格式示例 [`examples/g3_messages.example.jsonl`](examples/g3_messages.example.jsonl)。

## 4. 复核命令

在有本地数据目录的环境中生成清单：

```bash
python scripts/audit_sft_dataset.py \
  --dataset-root /path/to/agent_dataset_isolated_v1 \
  --candidate-root /path/to/G3_simulation_sft_v2 \
  --output sft/manifest.public.json
```

在发布仓库中验证已提交的清单：

```bash
python scripts/verify_sft_manifest.py sft/manifest.public.json
```

`benchmark/mixed120` 是评测集，不属于本目录的微调输入。
