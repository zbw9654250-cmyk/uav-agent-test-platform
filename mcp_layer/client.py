"""Client facade used by local Agent loops.

It keeps the call shape of an MCP client while using the in-process MCP
registry for offline development. Production can swap this class for the
stdio transport exposed by ``server.py``.
"""
from __future__ import annotations

import json
import os
from typing import Any

from .registry import MCP_TOOLS, call_tool


class LocalMcpClient:
    tools = MCP_TOOLS

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return call_tool(name, arguments)

    def call_openai_tool(self, call: dict[str, Any]) -> dict[str, Any]:
        function = call.get("function", {})
        try:
            arguments = json.loads(function.get("arguments", "{}"))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            return {"error": "malformed_tool_call", "detail": str(exc)}
        return self.call_tool(function.get("name", ""), arguments)


class ConfigurableMcpClient(LocalMcpClient):
    """Use local tools by default, or Streamable HTTP when configured."""

    def __init__(self, endpoint: str | None = None):
        self.transport = os.environ.get("MCP_TRANSPORT", "local").lower()
        self.endpoint = endpoint or os.environ.get("MCP_STREAMABLE_HTTP_URL", "http://127.0.0.1:8765/mcp")

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if self.transport in {"streamable-http", "http", "remote"}:
            from .streamable_http_client import call_remote_tool_sync
            return call_remote_tool_sync(name, arguments, base_url=self.endpoint)
        return super().call_tool(name, arguments)


client = ConfigurableMcpClient()
