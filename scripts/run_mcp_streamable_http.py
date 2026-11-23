from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mcp_layer.streamable_http_server import main


if __name__ == "__main__":
    raise SystemExit(main())
