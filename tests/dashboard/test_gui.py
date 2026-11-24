import json
import os
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
try:
    import tkinter as tk
    from dashboard import Dashboard
except ImportError:
    tk = Dashboard = None
import session_log as logs


@unittest.skipUnless(Dashboard and (os.environ.get("DISPLAY") and os.environ.get("ARDUCORE_SOFTWARE_DISPLAY") == "1"), "GUI tests require Tk and a software X display")
class GuiTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = Dashboard(self.root)
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args)

    def tearDown(self):
        if not self.app.closed:
            self.app.close()
        self.assertEqual(self.errors, [])

    def pump_until(self, condition, timeout=4):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.root.update()
            if condition():
                return
            time.sleep(0.01)
        self.fail("GUI did not reach expected state")

    def test_live_controls_fit_minimum_window(self):
        self.root.deiconify()
        self.root.geometry("1000x900")
        self.app.virtual_controls.pack(fill="x", side="bottom", before=self.app.player_frame, pady=(10, 0))
        self.root.update_idletasks()
        height = self.root.winfo_height()
        for widget in (self.app.scenario_button, self.app.play_button, self.app.record_button,
                       self.app.graphs["dist"], self.app.graphs["temp"]):
            bottom = widget.winfo_rooty() - self.root.winfo_rooty() + widget.winfo_height()
            self.assertLessEqual(bottom, height)
        self.assertGreaterEqual(self.app.graphs["temp"].winfo_height(), 100)

    def test_report_window_is_read_only_and_scenario_controls_need_live_source(self):
        window = self.app.show_validation()
        self.assertTrue(window.winfo_exists())
        from tkinter import ttk
        tables = [child for child in window.winfo_children() if isinstance(child, ttk.Treeview)]
        self.assertEqual(len(tables[0].get_children()), 6)
        window.destroy()
        self.app.update_scenarios()
        self.assertEqual(str(self.app.scenario_button["state"]), "disabled")
        self.assertFalse(self.app.apply_virtual_scenario())

    def test_filter_seek_and_invalid_measurement(self):
        self.app.player.seek(115)
        self.app.update_position()
        self.assertEqual(self.app.card_values["dist"]["text"], "--")
        self.assertEqual(self.app.card_values["state"]["text"], "FAULT")
        self.app.alarms_only.set(True)
        self.app.apply_filters()
        self.assertTrue(self.app.view)
        self.assertTrue(all(r.data["alarm"] for r in self.app.view))
        self.app.profile.set("uart")
        self.app.apply_filters()
        self.assertEqual(self.app.view, [])
        self.assertEqual(self.app.card_values["dist"]["text"], "--")
        self.app.draw_graphs()
        self.assertLess(len(self.app.graphs["dist"].find_all()), 1100)

    def test_async_load_and_nontelemetry_commands_never_execute(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "capture.jsonl"
            logs.export_records(path, logs.demo_session(2).records, synthetic=True)
            with path.open("a") as out:
                out.write(json.dumps({"type": "sent", "data": {"frame": "02 01 03 02 03"}}) + "\n")
            with mock.patch("dashboard.VirtualDevice") as device:
                self.app.load_file(path)
                self.pump_until(lambda: not self.app.loading)
                self.assertEqual(self.app.session.name, path.name)
                device.assert_not_called()
            self.assertFalse(self.app.send_virtual(1, 3))
            self.assertIsNone(self.app.virtual)

    def test_csv_and_jsonl_export_filter(self):
        self.app.alarms_only.set(True)
        self.app.apply_filters()
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "alarms.jsonl"
            with mock.patch("dashboard.filedialog.asksaveasfilename", return_value=str(path)):
                self.app.export("jsonl")
            session = logs.load_session(path)
            self.assertTrue(session.synthetic)
            self.assertTrue(all(r.data["alarm"] for r in session.records))
            with mock.patch("dashboard.filedialog.asksaveasfilename", return_value=str(path)), \
                 mock.patch("dashboard.messagebox.showerror") as error:
                self.app.export("jsonl")
                error.assert_called_once()

    def test_new_session_resets_speed_and_manual_redraw_does_not_leak_callbacks(self):
        self.app.speed.set("8x")
        self.app.change_speed()
        self.app.set_session(logs.demo_session(2))
        self.assertEqual(self.app.speed.get(), "1x")
        self.assertEqual(self.app.player.speed, 1)
        pending = {self.app.tick_id, self.app.plot_id}
        self.app.draw_graphs()
        self.app.close()
        remaining = set(self.root.tk.call("after", "info"))
        self.assertFalse(pending & remaining)

    def test_loader_failure_keeps_previous_session_and_close_cancels_callbacks(self):
        old = self.app.session
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid.log"
            path.write_text("not a recording")
            self.app.load_file(path)
            self.pump_until(lambda: not self.app.loading)
        self.assertIs(self.app.session, old)
        self.assertFalse(self.app.loading)
        self.app.close()
        self.assertTrue(self.app.closed)
        self.assertTrue(self.app.loader_cancel.is_set())


if __name__ == "__main__":
    unittest.main()
