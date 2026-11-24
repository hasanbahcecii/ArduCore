import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from acceptance_plan import COMMANDS, PROFILES, plan
from acceptance_cli import ResourceGuard, main
from acceptance_reports import load_acceptance, MAX_BYTES
from automatic_test import AutomaticTest


def completed(parent, profile="full"):
    identity = PROFILES.index(profile)
    source = mock.Mock(profile=identity, dropped=0)
    source.runner = parent / "runner"
    source.elf = parent / "image.elf"
    source.runner.write_bytes(b"runner")
    source.elf.write_bytes(b"image")
    now = [0.0]
    run = AutomaticTest(source, parent, clock=lambda: now[0], profile=profile)
    run.tick()
    while run.active:
        action = run.steps[run.index][1]
        if action in COMMANDS:
            command, data = COMMANDS[action]
            run.feed("sent", {"command": command, "data": data})
        else:
            run.feed("scenario", {"name": action})
        expected = run.steps[run.index][2]
        sample = {"profile": identity, "state": expected["state"],
                  "alarm": expected["state"] in (3, 4), "dist": 34.3, "temp": 24.9}
        for key, value in expected.items():
            if key.endswith("_min"):
                sample[key[:-4]] = max(sample[key[:-4]], value)
            elif key.endswith("_max"):
                sample[key[:-4]] = min(sample[key[:-4]], value)
            else:
                sample[key] = value
        now[0] += .25
        run.feed("telemetry", sample)
        now[0] += 1
        run.feed("telemetry", sample)
    return run


class AcceptancePlanTests(unittest.TestCase):
    def test_all_profile_plans_reports_and_disabled_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            for profile in PROFILES:
                with self.subTest(profile=profile):
                    run = completed(parent, profile)
                    self.assertEqual(run.status, "passed", run.reason)
                    self.assertEqual(len(run.results), 11 if profile == "full" else 6)
                    self.assertEqual(len(run.skipped), 0 if profile == "full" else 2 if profile in ("distance", "temperature") else 4)
                    archived = load_acceptance(run.directory / "report.json")
                    self.assertFalse(archived.active)
                    self.assertEqual(archived.profile, profile)
                    self.assertEqual(archived.capture(), run.directory / "telemetry.jsonl")

    def test_legacy_incomplete_tampered_and_contradictory_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            run = completed(Path(directory))
            path = run.directory / "report.json"
            original = json.loads(path.read_text())
            legacy = copy.deepcopy(original)
            for key in ("schema_version", "skipped", "plan_sha256", "telemetry_sha256"):
                legacy.pop(key, None)
            path.write_text(json.dumps(legacy))
            self.assertEqual(load_acceptance(path).status, "passed")
            incomplete = copy.deepcopy(original)
            incomplete["status"] = "running"
            path.write_text(json.dumps(incomplete))
            self.assertEqual(load_acceptance(path).status, "incomplete")
            contradictory = copy.deepcopy(original)
            contradictory["steps"][0]["observed"]["state"] = 0
            path.write_text(json.dumps(contradictory))
            with self.assertRaises(ValueError):
                load_acceptance(path)
            contradictory = copy.deepcopy(original)
            contradictory.pop("telemetry_sha256")
            path.write_text(json.dumps(contradictory))
            with self.assertRaises(ValueError):
                load_acceptance(path)
            contradictory = copy.deepcopy(original)
            contradictory["steps"][0]["hold_seconds"] = 5
            path.write_text(json.dumps(contradictory))
            with self.assertRaisesRegex(ValueError, "plan SHA-256"):
                load_acceptance(path)
            contradictory = copy.deepcopy(original)
            contradictory["queue_drops"] = 1
            path.write_text(json.dumps(contradictory))
            with self.assertRaises(ValueError):
                load_acceptance(path)
            path.write_text(json.dumps(original))
            archived = load_acceptance(path)
            with (run.directory / "telemetry.jsonl").open("a") as output:
                output.write("tampered")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                archived.capture()
            path.write_bytes(b"x" * (MAX_BYTES + 1))
            with self.assertRaises(ValueError):
                load_acceptance(path)

    def test_nan_malformed_and_unknown_schema_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            run = completed(Path(directory))
            path = run.directory / "report.json"
            data = json.loads(path.read_text())
            cases = [[], None, {"schema_version": 99}]
            data["steps"][0]["expected"]["temp_min"] = float("nan")
            cases.append(data)
            for value in cases:
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    load_acceptance(path)


class BatchCliTests(unittest.TestCase):
    def fake_run(self, runner, elf, profile, directory, stop, timeout, guard):
        # Unique results even when a profile repeats.
        folder = directory / ("fake-" + str(self.counter))
        self.counter += 1
        folder.mkdir()
        return mock.Mock(status="failed" if profile == self.fail_profile else "passed",
                         reason="", directory=folder, results=[{"status": "passed"}], skipped=[])

    def test_batch_counts_failures_and_repeats_with_no_skipped_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            self.counter, self.fail_profile = 0, "distance"
            with mock.patch("acceptance_cli.cached_artifacts", return_value=("runner", "elf")), \
                 mock.patch("acceptance_cli.run_one", side_effect=self.fake_run), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--all-profiles", "--repeat", "2", "--report-dir", directory]), 1)
            summary = json.loads(next(Path(directory).glob("*/batch.json")).read_text())
            self.assertEqual(len(summary["runs"]), 12)
            self.assertEqual(summary["not_run"], [])
            self.assertEqual(sum(row["status"] == "failed" for row in summary["runs"]), 2)

    def test_missing_artifacts_are_failure_not_skip(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch("acceptance_cli.cached_artifacts", side_effect=ValueError("missing image")), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--all-profiles", "--report-dir", directory]), 1)
            summary = json.loads(next(Path(directory).glob("*/batch.json")).read_text())
            self.assertTrue(all(row["status"] == "failed" for row in summary["runs"]))

    def test_guards_cancel_before_start_and_preserve_not_run(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(ResourceGuard, "check", return_value="Low memory"), \
                 mock.patch("acceptance_cli.run_one") as run, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--all-profiles", "--report-dir", directory]), 130)
                run.assert_not_called()
            summary = json.loads(next(Path(directory).glob("*/batch.json")).read_text())
            self.assertEqual(summary["status"], "cancelled")
            self.assertEqual(len(summary["not_run"]), 6)

    def test_post_run_guard_cannot_be_overridden_by_all_passed_status(self):
        with tempfile.TemporaryDirectory() as directory:
            self.counter, self.fail_profile = 0, None
            with mock.patch("acceptance_cli.cached_artifacts", return_value=("runner", "elf")), \
                 mock.patch("acceptance_cli.run_one", side_effect=self.fake_run), \
                 mock.patch.object(ResourceGuard, "check", side_effect=[None, "Disk budget exceeded"]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--report-dir", directory]), 130)
            summary = json.loads(next(Path(directory).glob("*/batch.json")).read_text())
            self.assertEqual(summary["runs"][0]["status"], "passed")
            self.assertEqual(summary["status"], "cancelled")

    @unittest.skipUnless(os.environ.get("ARDUCORE_SIM_RUNNER") and os.environ.get("ARDUCORE_SIM_ELF"), "Requires explicit full ELF")
    def test_wrong_image_is_a_failure_with_actual_firmware(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, str(ROOT / "tools/virtual_test.py"),
                "--profile", "uart", "--runner", os.environ["ARDUCORE_SIM_RUNNER"],
                "--elf", os.environ["ARDUCORE_SIM_ELF"], "--report-dir", directory],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=12)
            self.assertEqual(result.returncode, 1, result.stdout)
            summary = json.loads(next(Path(directory).glob("*/batch.json")).read_text())
            self.assertEqual(summary["runs"][0]["status"], "failed")
            self.assertIn("Expected profile", summary["runs"][0]["reason"])

    def test_guard_boundaries_and_no_tk_import(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch("acceptance_cli.Path.read_text", return_value="MemAvailable: 1 kB\n"):
                self.assertIn("memory", ResourceGuard(directory, memory_mib=3).check())
            guard = ResourceGuard(directory, budget_mib=1)
            (Path(directory) / "oversize").write_bytes(b"x" * (1048576 + 1))
            self.assertIn("budget", guard.check())
        code = "import sys; sys.path.insert(0," + repr(str(ROOT / "tools/host")) + "); import acceptance_cli; assert 'tkinter' not in sys.modules"
        subprocess.run([sys.executable, "-c", code], check=True, env=dict(os.environ, DISPLAY=""))

    @unittest.skipUnless(os.environ.get("ARDUCORE_SIM_RUNNER") and os.environ.get("ARDUCORE_SIM_ELF_DIR"), "Requires explicit simulator paths")
    def test_signals_save_partial_batch_and_reap_virtual_children(self):
        for signum in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=signum):
                self.exercise_signal(signum)

    def exercise_signal(self, signum):
        with tempfile.TemporaryDirectory() as directory:
            process = subprocess.Popen([sys.executable, str(ROOT / "tools/virtual_test.py"),
                "--all-profiles", "--runner", os.environ["ARDUCORE_SIM_RUNNER"],
                "--elf-dir", os.environ["ARDUCORE_SIM_ELF_DIR"], "--report-dir", directory],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
            try:
                deadline = time.monotonic() + 8
                while not list(Path(directory).glob("*/*/report.json")) and time.monotonic() < deadline:
                    self.assertIsNone(process.poll())
                    time.sleep(.02)
                self.assertTrue(list(Path(directory).glob("*/*/report.json")))
                children = set()
                deadline = time.monotonic() + 2
                while not children and time.monotonic() < deadline:
                    for task in Path("/proc", str(process.pid), "task").glob("*"):
                        try:
                            children.update((task / "children").read_text().split())
                        except FileNotFoundError:
                            pass
                    if not children:
                        time.sleep(.02)
                self.assertTrue(children, "No virtual child was observed before cancellation")
                process.send_signal(signum)
                output, _ = process.communicate(timeout=8)
                self.assertEqual(process.returncode, 130, output)
                summary = json.loads(next(Path(directory).glob("*/batch.json")).read_text())
                self.assertEqual(summary["status"], "cancelled")
                self.assertTrue(summary["not_run"])
                self.assertTrue(all(not Path("/proc", child).exists() for child in children))
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


if __name__ == "__main__":
    unittest.main()
