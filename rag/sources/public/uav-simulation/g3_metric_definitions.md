---
doc_id: g3_metric_definitions
version: "2.0.0"
title: G3 跟踪指标定义
kind: metric_definition
domain: g3
language: zh-CN
sensitivity: public
allowed_roles: [diagnoser, verifier, repairer]
source_type: repository
source_ref: scripts/run_online_validation.py
authority: explanatory
effective_from: "2026-09-20"
tags: [RMSE, MAE, error, span, diagnostic_features, screening]
---

# 基础跟踪指标

- `tracking_rmse_rad`：命令舵角与测量舵角残差的均方根，单位为 rad。
- `tracking_mae_rad`：命令舵角与测量舵角残差绝对值的平均值，单位为 rad。
- `max_abs_tracking_error_rad`：公开观测窗口内最大绝对残差，单位为 rad。
- `measured_angle_span_rad`：测量舵角最大值减最小值，单位为 rad。
- `samples`：参与计算的公开样本数，应与 `sample_count` 一致。

# 公开诊断特征

特征在公开采样的后半窗口上计算，仅用于给 Diagnoser 提供可重复的故障筛查依据：

- `post_slope`：测量角对命令角的最小二乘斜率。
- `post_correlation`：命令角与测量角的 Pearson 相关系数；方差为零时取 0。
- `post_residual_rmse`：相对拟合直线的残差均方根，单位为 rad。
- `post_mean_error`：测量角减命令角的平均值，单位为 rad。
- `flat_when_command_changes`：命令发生变化时测量值几乎不变的比例。
- `top5_repetition_fraction`：后窗口中出现频率最高的五个测量值占比。
- `max_repetition_fraction`：单一测量值的最大占比。

上述特征是公开数据的确定性派生量，不能当作 fault label、truth 或真实硬件诊断。

# 解读限制

指标只能支持当前公开观测窗口内的跟踪表现描述。小误差不能证明真实硬件无故障，大误差或
单个诊断特征也不能单独确定故障类别；Diagnoser 必须给出候选、证据引用和不确定性。

