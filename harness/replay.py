"""Offline replay checks for saved public traces."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .evaluator import evaluate_trace


def load_and_evaluate(path: str | Path) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    result = evaluate_trace(payload)
    result["trace_path"] = str(path)
    return result
