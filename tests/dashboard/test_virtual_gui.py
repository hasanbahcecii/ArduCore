import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
try:
    import tkinter as tk
    from dashboard import Dashboard
    from dashboard_source import EventRecorder
except ImportError:
    tk = Dashboard = EventRecorder = None
import session_log as logs

RUNNER = os.environ.get("ARDUCORE_SIM_RUNNER")
ELF = os.environ.get("ARDUCORE_SIM_ELF")


@unittest.skipUnless(Dashboard and RUNNER and ELF and os.environ.get("DISPLAY"), "Requires Tk display and explicit simulator paths")
class VirtualGuiTests(unittest.TestCase):
    def test_stream_command_capture_replay_and_shutdown(self):
        root = tk.Tk()
        root.withdraw()
        app = Dashboard(root)
        errors = []
        root.report_callback_exception = lambda *args: errors.append(args)
        def wait_for(condition, timeout=8):
            until = time.monotonic() + timeout
            while time.monotonic() < until:
                root.update()
                if condition():
                    return
                time.sleep(0.02)
            self.fail("Virtual GUI did not reach expected condition")
        try:
            with tempfile.TemporaryDirectory() as directory:
                capture = Path(directory) / "virtual.jsonl"
                app.start_virtual(RUNNER, ELF)
                source = app.virtual
                app.recorder = EventRecorder(capture, "simavr")
                wait_for(lambda: len(app.session.records) >= 2)
                self.assertEqual(app.session.source, "simavr")
                self.assertTrue(app.send_virtual(1, 3))
                wait_for(lambda: app.session.records[-1].data["state"] == 3)
                self.assertEqual(app.card_values["alarm"]["text"], "AKT\u0130F")
                self.assertTrue(app.send_virtual(1, 0))
                wait_for(lambda: app.session.records[-1].data["state"] == 0)
                app.stop_recording()
                app.stop_virtual()
                self.assertTrue(source.join(1))
                loaded = logs.load_session(capture)
                self.assertEqual(loaded.source, "simavr")
                self.assertFalse(loaded.synthetic)
                self.assertIn(3, [r.data["state"] for r in loaded.records])
                app.set_session(loaded)
                self.assertFalse(app.send_virtual(1, 3))
                self.assertIsNone(app.virtual)
        finally:
            app.close()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
