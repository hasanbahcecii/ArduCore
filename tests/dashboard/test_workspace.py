import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from validation_reports import load_report, DEFAULT_REPORT, MAX_BYTES
from virtual_scenarios import SCENARIOS, available, scenario
from dashboard_source import VirtualDevice

spec = importlib.util.spec_from_file_location("studio_launcher", ROOT / "tools/studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)


class WorkspaceTests(unittest.TestCase):
    def test_profile_aware_presets_never_send_reset(self):
        self.assertEqual(set(available(1)), set())
        self.assertEqual(set(available(2)), {"normal", "near", "distance_loss"})
        self.assertEqual(set(available(3)), {"normal", "hot", "temperature_loss"})
        for name in SCENARIOS:
            self.assertIsNotNone(scenario(name, 0))
        for name, profile in (("hot", 2), ("near", 3), ("normal", None), ("unknown", 0)):
            with self.assertRaises(ValueError):
                scenario(name, profile)
        device = VirtualDevice("missing", "missing")
        device.profile = 0
        device.thread = mock.Mock()
        device.thread.is_alive.return_value = True
        device.apply_scenario("near")
        self.assertEqual(device.commands.get_nowait(), ("scenario", "near"))
        for _ in range(16):
            device.apply_scenario("normal")
        with self.assertRaises(RuntimeError):
            device.apply_scenario("normal")
        device.stop()
        with self.assertRaises(RuntimeError):
            device.apply_scenario("normal")

    def test_report_six_profiles_and_bounded_malformed_inputs(self):
        report = load_report(DEFAULT_REPORT)
        self.assertEqual(len(report["rows"]), 6)
        original = json.loads(DEFAULT_REPORT.read_text())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            bad = []
            item = copy.deepcopy(original)
            item["profiles"][1]["profile"] = "full"
            bad.append(item)
            item = copy.deepcopy(original)
            item["profiles"][0]["memory"]["minimum_gap_bytes"] = 999999
            bad.append(item)
            item = copy.deepcopy(original)
            item["profiles"][0]["elf_sha256"] = "=FORMULA"
            bad.append(item)
            bad.extend([{}, [], None])
            for value in bad:
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    load_report(path)
            path.write_bytes(b"x" * (MAX_BYTES + 1))
            with self.assertRaises(ValueError):
                load_report(path)

    def test_demo_launch_never_prepares_or_opens_serial(self):
        with mock.patch.object(studio, "prepare") as build, \
             mock.patch.object(studio.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            self.assertEqual(studio.main(["--demo"]), 0)
            build.assert_not_called()
            self.assertEqual(run.call_args.args[0][-1], "--demo")
            self.assertEqual(run.call_args.kwargs["env"]["LIBGL_ALWAYS_SOFTWARE"], "1")
        with mock.patch.object(studio.subprocess, "run") as run:
            self.assertEqual(studio.main(["--check"]), 0)
            run.assert_not_called()

    def test_virtual_manifest_rejects_tamper_and_changed_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            runner, elf, manifest = studio.paths(cache, "full")
            elf.parent.mkdir(parents=True)
            runner.write_bytes(b"runner")
            runner.chmod(0o700)
            elf.write_bytes(b"elf")
            data = {"fingerprint": studio.fingerprint("full"),
                    "runner_sha256": studio.sha(runner), "elf_sha256": studio.sha(elf)}
            manifest.write_text(json.dumps(data))
            self.assertEqual(studio.cached(cache, "full"), (runner, elf))
            with mock.patch.object(studio, "fingerprint", return_value="changed"):
                with self.assertRaises(ValueError):
                    studio.cached(cache, "full")
            elf.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                studio.cached(cache, "full")
            manifest.write_text("[]")
            with self.assertRaises(ValueError):
                studio.cached(cache, "full")

    def test_prepare_requires_explicit_virtual_mode(self):
        with self.assertRaises(SystemExit):
            studio.main(["--prepare"])
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(studio.main(["--virtual", "--check", "--cache", directory]), 1)


if __name__ == "__main__":
    unittest.main()
