"""Compare two archived acceptance reports without opening a device."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "host"))
from report_compare import main
if __name__ == "__main__":
    raise SystemExit(main())
