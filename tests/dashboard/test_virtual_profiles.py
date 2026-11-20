"""Actual ELF checks for profile-aware virtual input controls."""
import os
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from dashboard_source import VirtualDevice
from virtual_scenarios import available

RUNNER = os.environ.get("ARDUCORE_SIM_RUNNER")
DIRECTORY = os.environ.get("ARDUCORE_SIM_ELF_DIR")
PROFILES = ("full", "uart", "distance", "temperature", "buzzer", "servo")


@unittest.skipUnless(RUNNER and DIRECTORY, "Requires explicit all-profile simulator paths")
class VirtualProfileTests(unittest.TestCase):
    def test_all_profiles_and_sensor_presets(self):
        for identity, name in enumerate(PROFILES):
            with self.subTest(profile=name):
                source = VirtualDevice(RUNNER, Path(DIRECTORY) / name / "arducore.ino.elf")
                source.start()
                records = []
                def wait_state(expected):
                    deadline = time.monotonic() + 6
                    while time.monotonic() < deadline:
                        for kind, data in source.poll():
                            if kind == "error":
                                self.fail(str(data))
                            if kind == "telemetry":
                                records.append(data)
                        if records and records[-1]["state"] == expected:
                            self.assertEqual(records[-1]["profile"], identity)
                            return
                        time.sleep(0.02)
                    self.fail("Profile did not reach expected state")
                try:
                    wait_state(1)
                    self.assertEqual(source.profile, identity)
                    choices = available(identity)
                    if choices:
                        alarm = "hot" if identity == 3 else "near"
                        source.apply_scenario(alarm)
                        wait_state(3)
                        source.apply_scenario("normal")
                        wait_state(1)
                    else:
                        with self.assertRaises(ValueError):
                            source.apply_scenario("normal")
                finally:
                    source.stop()
                    self.assertTrue(source.join(3))


if __name__ == "__main__":
    unittest.main()
