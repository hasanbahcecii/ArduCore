"""Bounded large-recording GUI regression check under a software X display."""
import argparse
import gc
import json
import os
from pathlib import Path
import resource
import sys
import tempfile
import time
import tkinter as tk

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
import session_log as logs
from dashboard import Dashboard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get("ARDUCORE_SOFTWARE_DISPLAY") != "1":
        parser.error("Use run_software_display.py; desktop display fallback is disabled")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "large.jsonl"
        source = logs.demo_session(24999.5)
        assert len(source.records) == logs.MAX_RECORDS
        logs.export_records(path, source.records, synthetic=True, source="demo")
        del source
        gc.collect()
        started = time.monotonic()
        loaded = logs.load_session(path)
        load_seconds = time.monotonic() - started
        assert len(loaded.records) == logs.MAX_RECORDS
        root = tk.Tk()
        root.withdraw()
        app = Dashboard(root, loaded)
        callback_errors = []
        root.report_callback_exception = lambda *exc: callback_errors.append(str(exc))
        try:
            started = time.monotonic()
            for i in range(20):
                app.alarms_only.set(bool(i % 2))
                app.apply_filters()
                app.player.seek(i * 1100)
                app.draw_graphs()
                app.update_position()
                root.update_idletasks()
                assert all(len(canvas.find_all()) <= 1100 for canvas in app.graphs.values())
            redraw_seconds = time.monotonic() - started
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
            assert peak < 384 * 1024 * 1024, peak
            assert not callback_errors, callback_errors
            result = {"records": len(loaded.records), "file_bytes": path.stat().st_size,
                      "load_seconds": round(load_seconds, 4), "redraw_cycles": 20,
                      "redraw_seconds": round(redraw_seconds, 4),
                      "peak_process_rss_bytes": peak, "process_rss_budget": 384 * 1024 * 1024,
                      "canvas_items": {key: len(canvas.find_all()) for key, canvas in app.graphs.items()},
                      "physical_ports_opened": False, "renderer": "Tk/Xvfb software"}
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(result, indent=2) + "\n")
            print(json.dumps(result))
        finally:
            app.close()


if __name__ == "__main__":
    main()
