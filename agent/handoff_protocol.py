"""Structured, public-only handoffs between Agent roles.

The payload intentionally contains references and bounded summaries instead of
another role's full prompt history. This makes handoffs auditable and keeps
private simulator state outside the model context.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Mapping


ROLES = {"planner", "executor", "diagnoser", "verifier", "repairer"}
ALLOWED_EDGES = {
    ("planner", "executor"),
    ("executor", "diagnoser"),
    ("diagnoser", "verifier"),
    ("verifier", "repairer"),
    ("repairer", "planner"),
    ("repairer", "executor"),
    ("repairer", "diagnoser"),
}
PRIVATE_KEYS = {"truth", "private", "raw_stdout", "api_key", "password", "secret"}


@dataclass(frozen=True)
class HandoffEnvelope:
    schema_version: str
    handoff_id: str
    run_id: str
    from_role: str
    to_role: str
    status: str
    artifact_ref: str | None
    evidence_refs: tuple[str, ...]
    public_summary: Mapping[str, Any]
    created_at: float

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["evidence_refs"] = list(self.evidence_refs)
        return data


def _stable_id(prefix: str, data: Mapping[str, Any]) -> str:
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"{prefix}_{hashlib.sha256(encoded.encode()).hexdigest()[:16]}"


def _public_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "<depth_limit>"
    if isinstance(value, Mapping):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key).lower()
            if any(marker in key_text for marker in PRIVATE_KEYS):
                continue
            safe[str(key)] = _public_value(item, depth=depth + 1)
        return safe
    if isinstance(value, (list, tuple)):
        return [_public_value(item, depth=depth + 1) for item in list(value)[:32]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        text = value if isinstance(value, str) else None
        if text and len(text) > 500:
            return text[:500] + "…"
        return value
    return str(value)[:200]


def create_handoff(
    *,
    run_id: str,
    from_role: str,
    to_role: str,
    status: str,
    artifact_ref: str | None = None,
    evidence_refs: list[str] | tuple[str, ...] = (),
    public_summary: Mapping[str, Any] | None = None,
) -> HandoffEnvelope:
    if from_role not in ROLES or to_role not in ROLES:
        raise ValueError("unknown_role")
    if (from_role, to_role) not in ALLOWED_EDGES:
        raise ValueError(f"handoff_edge_forbidden:{from_role}->{to_role}")
    safe_summary = _public_value(public_summary or {})
    payload = {
        "run_id": run_id,
        "from_role": from_role,
        "to_role": to_role,
        "status": status,
        "artifact_ref": artifact_ref,
        "evidence_refs": list(evidence_refs),
        "public_summary": safe_summary,
    }
    return HandoffEnvelope(
        schema_version="handoff.v1",
        handoff_id=_stable_id("handoff", payload),
        run_id=run_id,
        from_role=from_role,
        to_role=to_role,
        status=status,
        artifact_ref=artifact_ref,
        evidence_refs=tuple(str(x) for x in evidence_refs),
        public_summary=safe_summary,
        created_at=time.time(),
    )


def validate_handoff(envelope: Mapping[str, Any]) -> dict[str, Any]:
    required = {"schema_version", "handoff_id", "run_id", "from_role", "to_role", "status",
                "evidence_refs", "public_summary", "created_at"}
    missing = sorted(required - set(envelope))
    if missing:
        return {"valid": False, "code": "HANDOFF_FIELDS_MISSING", "missing": missing}
    edge = (envelope.get("from_role"), envelope.get("to_role"))
    if edge not in ALLOWED_EDGES:
        return {"valid": False, "code": "HANDOFF_EDGE_FORBIDDEN", "edge": list(edge)}
    if envelope.get("schema_version") != "handoff.v1":
        return {"valid": False, "code": "HANDOFF_SCHEMA_UNSUPPORTED"}
    if not isinstance(envelope.get("public_summary"), Mapping):
        return {"valid": False, "code": "HANDOFF_SUMMARY_NOT_PUBLIC_OBJECT"}
    serialized = json.dumps(envelope.get("public_summary"), ensure_ascii=False).lower()
    if any(marker in serialized for marker in ("api_key", "password", "raw_stdout")):
        return {"valid": False, "code": "HANDOFF_PRIVATE_FIELD"}
    return {"valid": True, "handoff_id": envelope["handoff_id"]}


def new_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:16]}"
