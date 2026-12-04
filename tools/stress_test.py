#!/usr/bin/env python3
"""Run or replay bounded, profile-aware accelerated simulator stress."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests/simulation"))
from stress_cli import main
if __name__ == "__main__":
    raise SystemExit(main())
