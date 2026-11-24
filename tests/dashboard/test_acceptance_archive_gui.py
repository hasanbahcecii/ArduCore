import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
try:
    import tkinter as tk
    from dashboard import Dashboard
except ImportError:
    tk = Dashboard = None
from test_acceptance_batch import completed


@unittest.skipUnless(Dashboard and (os.environ.get("DISPLAY") and os.environ.get("ARDUCORE_SOFTWARE_DISPLAY") == "1"), "Requires software Tk display")
class AcceptanceArchiveGuiTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = Dashboard(self.root)
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args)

    def tearDown(self):
        self.app.close()
        self.assertEqual(self.errors, [])

    def test_archive_opens_without_transport_and_replay_does_not_execute_actions(self):
        with tempfile.TemporaryDirectory() as directory:
            for profile in ("full", "distance", "temperature", "uart", "buzzer", "servo"):
                with self.subTest(profile=profile):
                    run = completed(Path(directory), profile)
                    with mock.patch("dashboard.VirtualDevice") as source:
                        panel = self.app.open_acceptance_report(run.directory / "report.json")
                        self.assertEqual(len(panel.table.get_children()), len(run.results))
                        self.assertEqual(panel.run.profile, profile)
                        self.assertIn(run.provenance["elf_sha256"], panel.variables[0].get())
                        self.assertEqual(panel.path_variable.get(), str(run.directory / "report.json"))
                        panel.replay_button.invoke()
                        deadline = time.monotonic() + 3
                        while self.app.loading and time.monotonic() < deadline:
                            self.root.update()
                            time.sleep(.01)
                        self.assertFalse(self.app.loading)
                        self.assertEqual(self.app.session.source, "simavr")
                        source.assert_not_called()
                        panel.window.destroy()

    def test_invalid_report_and_changed_log_preserve_current_session(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            bad = parent / "bad.json"
            bad.write_text("[]")
            old = self.app.session
            with self.assertRaises(ValueError):
                self.app.open_acceptance_report(bad)
            self.assertIs(self.app.session, old)
            run = completed(parent)
            panel = self.app.open_acceptance_report(run.directory / "report.json")
            with (run.directory / "telemetry.jsonl").open("a") as output:
                output.write("changed")
            with mock.patch("automatic_panel.messagebox.showerror") as error:
                panel.replay_button.invoke()
                error.assert_called_once()
            self.assertIs(self.app.session, old)
            panel.window.destroy()


if __name__ == "__main__":
    unittest.main()
