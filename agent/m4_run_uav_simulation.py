"""Compatibility-friendly uav-simulation launcher name."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

try:
    from .m4_run_g3 import main
except ImportError:
    from m4_run_g3 import main


if __name__ == "__main__":
    raise SystemExit(main())
