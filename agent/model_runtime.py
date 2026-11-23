"""Model-family-specific request options for the server candidate API."""
from __future__ import annotations

import os


def model_family() -> str:
    return os.environ.get("UAV_MODEL_FAMILY", "qwen3").strip().lower()


def chat_template_kwargs() -> dict[str, object]:
    # Qwen3 requires explicit non-thinking mode for this evaluation protocol.
    # Other families must receive no Qwen3-only keyword unless their server
    # deployment explicitly documents an equivalent option.
    if model_family() in {"qwen3", "qwen3-4b", "qwen3-32b"}:
        return {"enable_thinking": False}
    return {}
