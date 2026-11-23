"""Policy checks kept outside the model prompt."""
from __future__ import annotations

from typing import Any, Mapping


PRIVATE_MARKERS = ("truth", "private_path", "raw_stdout", "api_key", "password", "secret")


def contains_private_field(value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(
            any(marker in str(key).lower() for marker in PRIVATE_MARKERS) or contains_private_field(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(contains_private_field(item) for item in value)
    return False


def validate_public_result(result: Mapping[str, Any]) -> dict[str, Any]:
    private = contains_private_field(result)
    return {"valid": not private, "code": "PRIVATE_FIELD" if private else "PUBLIC_RESULT"}


def enforce_role_tool(role: str, tool_name: str, role_tools: Mapping[str, set[str]]) -> dict[str, Any]:
    allowed = role_tools.get(role, set())
    return {"allowed": tool_name in allowed, "role": role, "tool_name": tool_name,
            "allowed_tools": sorted(allowed)}
