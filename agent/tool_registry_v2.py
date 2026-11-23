"""Versioned local tool registry with the v2 public diagnosis contract.

All simulator and plan tools are reused from the registered v1 tool module.
Only the public diagnostic result is routed through the versioned classifier.
"""
from __future__ import annotations

from typing import Any

from agent.tool_registry import *  # noqa: F401,F403
from evaluation.ablation_v2.classification import classify_public_features


def diagnose_simulated_fault(job_ref: str) -> dict[str, Any]:
    obs = get_public_observations(job_ref)
    if "observation_ref" not in obs:
        return {"status": "not_ready", "job_ref": job_ref}
    return classify_public_features(
        obs.get("diagnostic_features"),
        obs.get("metrics"),
        job_ref=job_ref,
        observation_ref=str(obs.get("observation_ref", "")),
    )
