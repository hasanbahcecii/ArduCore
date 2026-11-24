#!/usr/bin/env python3
"""Run profile-aware acceptance checks without Tk, display, GPU or serial ports."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "host"))
from acceptance_cli import main

if __name__ == "__main__":
    raise SystemExit(main())
