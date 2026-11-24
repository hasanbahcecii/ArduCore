import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from acceptance_batches import load_batch
from test_acceptance_batch import completed
try:
    import tkinter as tk
    from dashboard import Dashboard
except ImportError:
    tk = Dashboard = None


def batch_fixture(parent):
    runs = [completed(parent, name) for name in ("full", "uart")]
    data = {"kind": "virtual_acceptance_batch", "schema_version": 1,
            "source": "simavr", "hardware_verified": False, "profiles": ["full", "uart"],
            "repeat": 1, "status": "passed", "not_run": [], "runs": []}
    for run in runs:
        data["runs"].append({"iteration": 1, "profile": run.profile, "status": "passed", "reason": "",
                             "report": str((run.directory / "report.json").relative_to(parent)),
                             "passed_steps": len(run.results), "applicable_steps": len(run.results)})
    path = parent / "batch.json"
    path.write_text(json.dumps(data))
    return path, data


class BatchArchiveTests(unittest.TestCase):
    def test_consistency_and_relative_reference_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            path, original = batch_fixture(Path(directory))
            self.assertEqual(len(load_batch(path)["entries"]), 2)
            for reference in ("../report.json", "/tmp/report.json"):
                data = copy.deepcopy(original)
                data["runs"][0]["report"] = reference
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    load_batch(path)
            data = copy.deepcopy(original)
            data["runs"].pop()
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_batch(path)
            data["status"] = "running"
            path.write_text(json.dumps(data))
            saved = load_batch(path)
            self.assertEqual(saved["status"], "incomplete")
            self.assertIn("incomplete", [row["status"] for row in saved["entries"]])
            data = copy.deepcopy(original)
            data["runs"][0]["applicable_steps"] = 0
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_batch(path)

    def test_symbolic_reference_cannot_escape(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            path, data = batch_fixture(Path(directory))
            alias = Path(directory) / "escape"
            alias.symlink_to(outside, target_is_directory=True)
            data["runs"][0]["report"] = "escape/report.json"
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_batch(path)


@unittest.skipUnless(Dashboard and (os.environ.get("DISPLAY") and os.environ.get("ARDUCORE_SOFTWARE_DISPLAY") == "1"), "Requires software Tk")
class BatchArchiveGuiTests(unittest.TestCase):
    def test_batch_opens_and_drills_down_without_transport(self):
        root = tk.Tk()
        root.withdraw()
        app = Dashboard(root)
        errors = []
        root.report_callback_exception = lambda *args: errors.append(args)
        try:
            with tempfile.TemporaryDirectory() as directory:
                path, data = batch_fixture(Path(directory))
                with mock.patch("dashboard.VirtualDevice") as device:
                    window = app.open_acceptance_report(path)
                    self.assertEqual(len(window.report_table.get_children()), 2)
                    self.assertEqual(window.report_path_variable.get(), str(path))
                    window.report_table.selection_set("1")
                    # Invoke the explicit drill-down action.
                    from tkinter import ttk
                    button = next(child for child in window.winfo_children() if isinstance(child, ttk.Button))
                    button.invoke()
                    device.assert_not_called()
                    window.destroy()
        finally:
            app.close()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
