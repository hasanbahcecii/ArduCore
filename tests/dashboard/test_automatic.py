import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from automatic_test import AutomaticTest, STEPS
from session_log import load_session

try:
    import tkinter as tk
    from dashboard import Dashboard
except ImportError:
    tk = Dashboard = None


class AutomaticUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        self.source = mock.Mock(profile=0, dropped=0)
        self.source.runner = self.directory / "runner"
        self.source.elf = self.directory / "firmware.elf"
        self.source.runner.write_bytes(b"runner")
        self.source.elf.write_bytes(b"elf")
        self.now = 0.0
        self.run = AutomaticTest(self.source, self.directory, clock=lambda: self.now)

    def tearDown(self):
        self.run.cancel()
        self.tmp.cleanup()

    def marker(self):
        action = STEPS[self.run.index][1]
        if action == "reset":
            self.run.feed("sent", {"command": 255, "data": 0})
        else:
            self.run.feed("scenario", {"name": action})

    def sample(self):
        name, action, expected, hold = STEPS[self.run.index]
        return {"state": expected["state"], "profile": 0,
                "alarm": expected["state"] in (3, 4),
                "dist": -1 if action == "distance_loss" else 13.7 if action == "near" else 34.3,
                "temp": -1 if action == "temperature_loss" else 44.9 if action == "hot" else 24.9}

    def test_complete_report_capture_and_explicit_reset_steps(self):
        self.run.tick()
        while self.run.active:
            self.marker()
            self.now += .25
            self.run.feed("telemetry", self.sample())
            self.now += 1
            self.run.feed("telemetry", self.sample())
        report = json.loads((self.run.directory / "report.json").read_text())
        self.assertEqual(report["status"], "passed")
        self.assertTrue(all(step["status"] == "passed" for step in report["steps"]))
        self.assertFalse(report["hardware_verified"])
        self.assertEqual(self.source.send.call_count, 2)
        self.assertTrue(self.run.recorder.output.closed)
        capture = load_session(self.run.directory / "telemetry.jsonl")
        self.assertEqual(capture.source, "simavr")
        self.assertFalse(capture.synthetic)

    def test_stale_or_unmarked_samples_cannot_pass_and_timeout_is_failure(self):
        self.run.tick()
        self.now = 1
        self.run.feed("telemetry", self.sample())
        self.now = 2
        self.run.feed("telemetry", self.sample())
        self.assertEqual(self.run.index, 0)
        self.run.feed("scenario", {"name": "near"})
        self.assertIsNone(self.run.marker)
        self.now = 9
        self.run.tick()
        self.assertEqual(self.run.status, "failed")
        self.assertIn("Timed out", self.run.reason)

    def test_one_sample_cannot_pass_and_dropped_events_fail(self):
        self.run.tick()
        self.marker()
        self.now += .25
        self.run.feed("telemetry", self.sample())
        self.now += 1
        self.run.tick()
        self.assertEqual(self.run.index, 0)
        self.source.dropped = 1
        self.run.feed("telemetry", self.sample())
        self.assertEqual(self.run.status, "failed")

    def test_cancel_wrong_profile_and_disconnect_are_not_passes(self):
        self.run.cancel()
        self.run.cancel()
        self.assertEqual(json.loads((self.run.directory / "report.json").read_text())["status"], "cancelled")
        self.source.profile = 2
        other = AutomaticTest(self.source, self.directory, clock=lambda: self.now)
        other.tick()
        self.assertEqual(other.status, "failed")
        other = AutomaticTest(self.source, self.directory, clock=lambda: self.now)
        other.feed("disconnected", {})
        self.assertEqual(other.status, "failed")

    def test_premature_completion_is_not_a_pass(self):
        self.run.tick()
        self.run.finish("passed")
        self.assertEqual(self.run.status, "failed")
        self.assertEqual(json.loads((self.run.directory / "report.json").read_text())["status"], "failed")

    def test_report_write_failure_cannot_be_a_pass(self):
        self.run.tick()
        with mock.patch.object(self.run, "save", side_effect=OSError("report unavailable")):
            self.run.finish("passed")
        self.assertEqual(self.run.status, "failed")
        self.assertTrue(self.run.recorder.output.closed)
        saved = json.loads((self.run.directory / "report.json").read_text())
        self.assertNotEqual(saved["status"], "passed")

    def test_storage_failure_is_failed_and_closes_capture(self):
        self.run.tick()
        with mock.patch.object(self.run.recorder, "write", side_effect=OSError("disk unavailable")):
            self.run.feed("telemetry", self.sample())
        self.assertEqual(self.run.status, "failed")
        self.assertTrue(self.run.recorder.output.closed)
        self.assertEqual(json.loads((self.run.directory / "report.json").read_text())["status"], "failed")


@unittest.skipUnless(Dashboard and (os.environ.get("DISPLAY") and os.environ.get("ARDUCORE_SOFTWARE_DISPLAY") == "1") and os.environ.get("ARDUCORE_SIM_RUNNER") and
                     os.environ.get("ARDUCORE_SIM_ELF"), "Requires Tk software display and explicit simulator")
class AutomaticGuiTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = Dashboard(self.root)
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args)
        self.app.start_virtual(os.environ["ARDUCORE_SIM_RUNNER"], os.environ["ARDUCORE_SIM_ELF"])
        self.wait(lambda: self.app.virtual.profile == 0 and str(self.app.auto_button["state"]) == "normal")

    def tearDown(self):
        self.app.close()
        self.assertEqual(self.errors, [])

    def wait(self, condition, seconds=40):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.root.update()
            if condition():
                return
            time.sleep(.02)
        self.fail("Automatic GUI condition timed out")

    def test_actual_elf_all_steps_and_persisted_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(os.environ.get("ARDUCORE_AUTOTEST_REPORT_DIR", folder))
            output.mkdir(parents=True, exist_ok=True)
            run = self.app.start_auto_test(output)
            self.assertFalse(self.app.send_virtual(1, 3))
            self.assertFalse(self.app.apply_virtual_scenario())
            self.assertEqual(str(self.app.command_buttons[0]["state"]), "disabled")
            self.wait(lambda: not run.active)
            self.assertEqual(run.status, "passed", run.reason)
            report = json.loads((run.directory / "report.json").read_text())
            self.assertEqual(len(report["steps"]), len(STEPS))
            self.assertTrue(all(item["status"] == "passed" for item in report["steps"]))
            session = load_session(run.directory / "telemetry.jsonl")
            self.assertTrue(any(item.data["state"] == 4 for item in session.records))
            self.assertEqual(self.app.session.records[-1].data["state"], 1)

    @unittest.skipUnless(os.environ.get("ARDUCORE_SIM_ELF_DIR"), "Requires all-profile ELF directory")
    def test_uart_profile_ui_runs_only_applicable_checks(self):
        image = Path(os.environ["ARDUCORE_SIM_ELF_DIR"]) / "uart/arducore.ino.elf"
        self.app.start_virtual(os.environ["ARDUCORE_SIM_RUNNER"], image)
        self.wait(lambda: self.app.virtual.profile == 1 and str(self.app.auto_button["state"]) == "normal")
        self.assertEqual(str(self.app.scenario_button["state"]), "disabled")
        with tempfile.TemporaryDirectory() as folder:
            run = self.app.start_auto_test(folder)
            self.wait(lambda: not run.active)
            self.assertEqual(run.status, "passed", run.reason)
            self.assertEqual(run.profile, "uart")
            self.assertEqual(len(run.results), 6)
            self.assertEqual(len(run.skipped), 4)

    def test_existing_manual_capture_is_not_interrupted(self):
        from dashboard_source import EventRecorder
        with tempfile.TemporaryDirectory() as folder:
            self.app.recorder = EventRecorder(Path(folder) / "manual.jsonl", "simavr")
            source = self.app.virtual
            with self.assertRaises(ValueError):
                self.app.start_auto_test(folder)
            self.assertIs(self.app.virtual, source)
            self.assertFalse(self.app.recorder.output.closed)
            self.app.stop_recording()

    def test_cancellation_stops_child_and_writes_partial_result(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch("dashboard.DEFAULT_OUTPUT", Path(folder)):
                self.app.auto_button.invoke()
            run = self.app.auto_run
            self.assertIsNotNone(run)
            source = self.app.virtual
            self.app.cancel_auto_test()
            self.assertTrue(source.join(1))
            self.assertIsNone(self.app.virtual)
            self.assertEqual(run.status, "cancelled")
            self.assertEqual(json.loads((run.directory / "report.json").read_text())["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
