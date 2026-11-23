"""MCP Streamable HTTP entrypoint for the Agent platform.

The stdio server remains available for local development. This entrypoint is
the deployment-oriented path used by a web service or an Agent gateway.
"""
from __future__ import annotations

import argparse
import os

from .server import mcp


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the UAV Agent MCP server over Streamable HTTP")
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "8765")))
    parser.add_argument("--path", default=os.environ.get("MCP_HTTP_PATH", "/mcp"))
    parser.add_argument("--stateless", action="store_true", help="Use stateless HTTP sessions for horizontally scaled workers")
    args = parser.parse_args()
    mcp.run(
        transport="streamable-http",
        host=args.host,
        port=args.port,
        streamable_http_path=args.path,
        stateless_http=args.stateless,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
