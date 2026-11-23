"""Versioned public-feature classifier for the ablation tool chain.

The classifier never reads simulator truth.  Low-excitation windows are
returned as insufficient evidence, and overlapping gain/saturation rules are
reported as an ambiguity instead of being resolved by branch order.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Mapping


FAULT_TYPES = ("bias", "jam", "saturation", "travel_gain_loss")


def _finite(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _ref(job_ref: str, candidates: list[dict[str, Any]]) -> str:
    payload = json.dumps({"job_ref": job_ref, "candidates": candidates},
                         ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return "fault_diagnosis_v2_" + hashlib.sha256(payload.encode()).hexdigest()[:16]


def classify_public_features(
    features: Mapping[str, Any] | None,
    metrics: Mapping[str, Any] | None,
    *,
    job_ref: str,
    observation_ref: str,
) -> dict[str, Any]:
    features = features if isinstance(features, Mapping) else {}
    metrics = metrics if isinstance(metrics, Mapping) else {}
    fit_names = ("post_slope", "post_correlation", "post_residual_rmse",
                 "flat_when_command_changes")
    low_excitation = bool(features.get("low_excitation"))
    command_variance = _finite(features.get("command_variance_rad2"))
    if command_variance is not None and command_variance < 1e-6:
        low_excitation = True
    missing_fit = [name for name in fit_names if _finite(features.get(name)) is None]
    degenerate_fit = (
        not low_excitation
        and all(_finite(features.get(name)) == 0.0 for name in
                ("post_slope", "post_correlation", "post_residual_rmse",
                 "flat_when_command_changes"))
        and (_finite(features.get("max_repetition_fraction")) or 0.0) >= 0.95
    )
    if low_excitation or degenerate_fit or missing_fit:
        reason = "low_excitation" if low_excitation else "missing_diagnostic_features"
        candidates = [{"fault_type": "unknown", "confidence": 0.0,
                       "evidence": [reason]}]
        status = "insufficient_public_excitation"
        uncertainty = ["公开观测不足以区分故障类型"]
    else:
        rmse = _finite(metrics.get("tracking_rmse_rad"))
        max_error = _finite(metrics.get("max_abs_tracking_error_rad"))
        slope = _finite(features.get("post_slope"))
        correlation = _finite(features.get("post_correlation"))
        residual = _finite(features.get("post_residual_rmse"))
        mean_error = _finite(features.get("post_mean_error"))
        flat_fraction = _finite(features.get("flat_when_command_changes"))
        repetition = _finite(features.get("max_repetition_fraction"))
        values = (rmse, max_error, slope, correlation, residual, mean_error,
                  flat_fraction, repetition)
        if any(value is None for value in values):
            candidates = [{"fault_type": "unknown", "confidence": 0.0,
                           "evidence": ["missing_public_metrics"]}]
            status = "insufficient_public_features"
            uncertainty = ["公开指标不完整，无法可靠分类"]
        elif rmse < 0.01 and max_error < 0.01 and slope > 0.90 and correlation > 0.98:
            candidates = [{"fault_type": "normal", "confidence": 0.72,
                           "evidence": ["公开观测误差处于正常筛查范围"]}]
            status = "no_fault_detected"
            uncertainty = []
        else:
            gain = slope < 0.65 and residual < 0.0065
            saturation = slope < 0.80 and (residual >= 0.006 or flat_fraction >= 0.015)
            if gain and saturation:
                candidates = [
                    {"fault_type": "travel_gain_loss", "confidence": 0.50,
                     "evidence": ["增益损失判据成立"]},
                    {"fault_type": "saturation", "confidence": 0.50,
                     "evidence": ["饱和判据成立"]},
                ]
                status = "ambiguous_public_features"
                uncertainty = ["增益损失与饱和判据重叠"]
            elif slope < 0.15 or correlation < 0.55 or repetition > 0.18:
                candidates = [{"fault_type": "jam", "confidence": 0.78,
                               "evidence": ["相关性低或输出重复值集中"]}]
                status = "suspected"
                uncertainty = []
            elif slope >= 0.80 or abs(mean_error) >= 0.015:
                candidates = [{"fault_type": "bias", "confidence": 0.74,
                               "evidence": ["误差达到阈值且输出保持近似线性"]}]
                status = "suspected"
                uncertainty = []
            elif gain:
                candidates = [{"fault_type": "travel_gain_loss", "confidence": 0.68,
                               "evidence": ["输出增益明显下降且残差较小"]}]
                status = "suspected"
                uncertainty = []
            elif saturation:
                candidates = [{"fault_type": "saturation", "confidence": 0.66,
                               "evidence": ["输出出现受限或平台化"]}]
                status = "suspected"
                uncertainty = []
            else:
                candidates = [{"fault_type": "unknown", "confidence": 0.20,
                               "evidence": ["公开观测不足以唯一确定故障类型"]}]
                status = "suspected"
                uncertainty = ["公开观测不足以唯一确定故障类型"]
    return {
        "version": "classification_v2",
        "status": status,
        "diagnosis_ref": _ref(job_ref, candidates),
        "job_ref": job_ref,
        "observation_ref": observation_ref,
        "candidate_faults": candidates,
        "uncertainty": uncertainty,
        "evidence_refs": [observation_ref] if observation_ref else [],
    }
