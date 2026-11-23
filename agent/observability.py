"""Small JSONL trace sink for role and tool events.

The sink accepts already-sanitized public fields.  It does not inspect or
persist prompts, API keys, private truth labels, or raw process output.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


class JsonlTraceLogger:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def emit(self, *, run_id: str, role: str, event_type: str,
             status: str, details: dict[str, Any] | None = None,
             latency_ms: float | None = None) -> dict[str, Any]:
        event: dict[str, Any] = {
            "run_id": run_id,
            "role": role,
            "event_type": event_type,
            "status": status,
            "created_at": time.time(),
        }
        if latency_ms is not None:
            event["latency_ms"] = round(float(latency_ms), 3)
        if details:
            event["details"] = details
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event
