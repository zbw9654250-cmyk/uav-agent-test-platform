---
doc_id: g3_public_observation_schema
version: "2.1.0"
title: G3 公开观测摘要字段
kind: observation_schema
domain: g3
language: zh-CN
sensitivity: public
allowed_roles: [diagnoser, verifier, repairer]
source_type: repository
source_ref: scripts/run_online_validation.py
authority: schema
effective_from: "2026-09-20"
tags: [observation, metrics, diagnostic_features, privacy, online_replay]
---

# 必需字段

通用仿真和正式在线回放的公开摘要都必须包含 `observation_ref`、对应的 `job_ref`、
`units`、`sample_count`、`time_range_s`、`metrics`、`sampled_observations`、
`diagnostic_features` 和 `privacy`。`command_range_rad` 与 `measured_range_rad` 是通用
仿真摘要可提供的可选字段，正式回放不依赖它们。

# 单位和数值

- `units.time` 必须为 `s`，`units.angle` 必须为 `rad`。
- `time_range_s` 是两个有限数值组成的区间，且结束值不小于开始值。
- `sample_count` 必须是正整数，并与公开采样的实际数量一致。
- 每个 `sampled_observations` 项只能包含 `sim_time_s`、`commanded_elevator_rad` 和
  `measured_elevator_rad` 三个数值字段。
- `metrics` 必须包含 `samples`、`tracking_rmse_rad`、`tracking_mae_rad`、
  `max_abs_tracking_error_rad` 和 `measured_angle_span_rad`，所有角度误差单位为 rad。

# 公开诊断特征

`diagnostic_features` 只能由公开采样派生，允许包含 `post_slope`、`post_correlation`、
`post_residual_rmse`、`post_mean_error`、`flat_when_command_changes`、
`top5_repetition_fraction` 和 `max_repetition_fraction`。这些是筛查特征，不是隐藏标签、
真值或硬件状态；缺失特征时 Diagnoser 应降低结论确定性。

# 隐私

`privacy` 应明确声明公开前缀范围，例如 `public prefix only; no private labels or future
observations`。摘要不得包含 fault label、truth、私有路径、原始 stdout、API key、完整内部
检查对象或未裁剪的历史消息。Verifier 必须同时检查字段白名单和引用是否属于当前 `job_ref`。
