---
doc_id: g3_fault_diagnostic_criteria
version: "1.0.0"
title: G3 公开故障判据与特征语义
kind: diagnostic_criteria
domain: g3
language: zh-CN
sensitivity: public
allowed_roles: [diagnoser, verifier, repairer, evaluator]
source_type: repository
source_ref: evaluation/ablation_v2/classification.py; evaluation/ablation_v2/modules.py
authority: explanatory
effective_from: "2026-11-08"
tags: [bias, jam, saturation, travel_gain_loss, diagnostic_features, evidence]
---

# 使用边界

这些规则只解释当前公开观测前缀中的物理线索，不读取 truth、故障标签、未来观测或私有路径。
它们不能单独证明真实硬件状态，也不能把候选集合当作最终标签。Diagnoser必须同时检查激励是否充分、
支持证据、反证和当前时间范围；证据冲突时使用 `unknown` 或 `suspected`。

# 字段语义

- `post_slope` / `response_slope`：测量角对命令角的拟合响应斜率。接近1表示响应幅值大致跟随，明显低于1表示响应幅值被压缩；它不是故障标签。
- `post_intercept_rad` / `response_intercept_rad`：拟合截距，描述固定偏移线索。
- `post_mean_error` / `bias_offset_rad`：测量角减命令角的平均偏差，描述稳定残差偏移线索。
- `post_residual_rmse` / `residual_rms_rad`：相对拟合响应的残差规模；必须结合斜率、相关性和激励一起解释。
- `flat_when_command_changes`：命令发生变化时测量值近似不变的比例；高值支持“响应不随动”线索。
- `boundary_contact_fraction`、`boundary_dwell_max_s`：测量响应接近自身观测边界的比例和最长持续时间；它们是边界平台线索，不等于饱和标签。
- `low_excitation`、`quality_flags`：证据质量标志。激励不足或关键动态字段缺失时，不能确认故障。
- `non_follow_command_change_fraction`、`deadzone_duration_max_s`：命令变化后响应不随动的比例和最长连续持续时间；应优先使用局部窗口，而不是只看全前缀平均值。
- `command_response_ratio_median`：有效命令变化对应的响应变化比例，用于描述跟随程度，不是故障标签。
- `residual_sign_consistency`、`residual_mean_shift_rad`：残差符号稳定性和前后半段偏移变化，用于判断偏置是否持续。
- `boundary_command_aligned_fraction`、`local_windows`：边界接触是否与命令极值同时出现，以及各局部窗口的动态证据。观测自身的最小/最大值不能自动当作物理执行器限幅。
- `public_screening`：基于公开特征的确定性候选筛查卡，包含候选、支持证据和不确定性。它不是 truth、confirmed 标签或最终诊断；Diagnoser必须结合原始特征和局部窗口复核。

# 四类故障的公开物理线索

- **bias**：命令变化后响应仍大致线性跟随，斜率接近正常范围，但测量角相对命令角存在稳定、持续的残差偏移；应结合 `residual_sign_consistency` 和前后窗口偏移一致性。单次大误差不能单独确认 bias。
- **jam**：命令发生多次有效变化，而测量响应长期不随动；支持证据包括较低响应斜率、较高 `flat_when_command_changes`、较高 `non_follow_command_change_fraction` 或较长 `deadzone_duration_max_s`。局部不随动区间比全前缀平均值更有判别力。若没有有效命令变化，不能确认 jam。
- **travel_gain_loss**：在多个有效命令变化点上响应斜率持续低于正常，且没有充分的边界平台或截断证据；残差可以存在，但不能只凭斜率一个字段确认。
- **saturation**：命令继续变化时响应在边界附近形成平台、截断或持续边界接触；需要边界接触/平台的时间证据。残差规模或平坦响应比例可以作为候选生成线索，但不能单独确认 saturation；单纯低斜率可能与 travel_gain_loss 重叠。

# 判别顺序与歧义规则

1. 先检查当前前缀是否有足够激励、样本和关键动态字段。
2. 再比较响应斜率、残差偏移、残差规模、命令变化时的跟随程度和边界持续证据。
3. bias、jam、saturation、travel_gain_loss必须逐一列出支持证据和反证；不能因为存在残差就默认 bias。
4. travel_gain_loss与saturation的低斜率线索可能重叠。没有边界平台证据时优先保留增益损失候选；有明确边界持续证据时才提高饱和候选，并可输出二者的 `suspected` 候选集合。
5. `case_primary_fault`只能在证据最支持的类别中选择；无法唯一判定时使用 `unknown`，并说明缺失或冲突字段。

# 交接要求

Diagnoser传给Verifier时必须保留字段名、数值、单位、当前 `observation_ref`、支持证据、反证和不确定性。
Verifier可以修正格式或降低确定性，但不能删除用于判别的特征，也不能把候选集合改写成 confirmed 标签。
