"""Public request failure types and vLLM context-limit evidence.

Token counts are taken from the actual server rejection, never estimated from
characters or used to truncate model history.  These types are control metadata;
they do not provide answers, arguments, or additional generation budget.
"""
from __future__ import annotations

import json
import re
from typing import Any


NONRECOVERABLE_REQUEST_CODES = frozenset({
    "MODEL_AUTH_FAILED", "MODEL_NOT_AVAILABLE", "MODEL_CONFIGURATION_INVALID",
})


def error_message(body: str) -> str:
    try:
        value: Any = json.loads(body)
    except (ValueError, TypeError):
        return body
    if isinstance(value, dict):
        error = value.get("error", value)
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
        if isinstance(value.get("detail"), str):
            return value["detail"]
    return body


def context_budget(body: str) -> dict[str, int] | None:
    """Read the exact maximum/input counts reported by deployed vLLM."""
    message = error_message(body)
    limit = re.search(r"maximum context length (?:is|=)\s*(\d+)\s*tokens", message, re.I)
    prompt = re.search(r"(?:request has|requested)\s*(\d+)\s*(?:input|prompt) tokens", message, re.I)
    if not prompt:
        prompt = re.search(r"requested\s*(\d+)\s*tokens in (?:the|your) messages", message, re.I)
    if not limit or not prompt:
        return None
    maximum, input_tokens = int(limit.group(1)), int(prompt.group(1))
    if maximum <= 0:
        return None
    return {"context_limit": maximum, "prompt_tokens": input_tokens,
            "remaining_tokens": maximum - input_tokens}


def request_error_code(status: int, body: str) -> str:
    if status in {401, 403}:
        return "MODEL_AUTH_FAILED"
    if status == 404:
        return "MODEL_NOT_AVAILABLE"
    message = error_message(body).lower()
    if status == 400 and (context_budget(body) is not None or
                          "maximum context length" in message):
        return "MODEL_REQUEST_CONTEXT_EXHAUSTED"
    if status in {408, 409, 425, 429, 500, 502, 503, 504}:
        return "MODEL_REQUEST_TRANSIENT"
    if status == 400 and any(marker in message for marker in (
        "extra inputs are not permitted", "unknown parameter", "unsupported parameter",
        "tool_choice function", "tool choice function", "tool parser has not been set",
    )):
        return "MODEL_CONFIGURATION_INVALID"
    return "MODEL_REQUEST_FAILED"
