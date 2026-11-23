"""Small async MCP client used by remote Agent workers."""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def _content_to_json(result: Any) -> dict[str, Any]:
    if isinstance(result, dict):
        return result
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured
    blocks = getattr(result, "content", None) or []
    text_blocks = [getattr(block, "text", "") for block in blocks if getattr(block, "text", None)]
    if text_blocks:
        try:
            value = json.loads(text_blocks[0])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    return {"is_error": bool(getattr(result, "isError", False)), "content": text_blocks}


async def call_remote_tool(
    name: str,
    arguments: dict[str, Any],
    *,
    base_url: str | None = None,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    endpoint = (base_url or os.environ.get("MCP_SERVER_URL", "http://127.0.0.1:8765/mcp")).rstrip("/")
    async with streamable_http_client(endpoint) as streams:
        # MCP SDK 2.x yields two streams. Older preview builds yielded a
        # third session handle, so accept both shapes for a portable client.
        if len(streams) == 2:
            read_stream, write_stream = streams
        else:
            read_stream, write_stream = streams[:2]
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timeout_seconds) as session:
            await session.initialize()
            result = await session.call_tool(name, arguments)
            return _content_to_json(result)


def call_remote_tool_sync(name: str, arguments: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    return asyncio.run(call_remote_tool(name, arguments, **kwargs))
