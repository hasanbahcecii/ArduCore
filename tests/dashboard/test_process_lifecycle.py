"""Regression checks for stalled simulator startup/exchange cancellation."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from dashboard_source import VirtualDevice


class ProcessLifecycleTests(unittest.TestCase):
    def run_stalled(self, startup):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            marker = folder / "phase"
            runner = folder / "runner"
            # Remains alive unless its owner kills/reaps it; no physical I/O.
            program = (
                "#!" + sys.executable + "\nimport os,signal,time\n"
                "from pathlib import Path\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                + ("" if startup else "print('READY', flush=True)\ninput()\n")
                + "Path(" + repr(str(marker)) + ").write_text(str(os.getpid()))\n"
                "while True: time.sleep(1)\n"
            )
            runner.write_text(program)
            runner.chmod(0o700)
            elf = folder / "unused.elf"
            elf.touch()
            source = VirtualDevice(runner, elf)
            source.start()
            try:
                deadline = time.monotonic() + 3
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(marker.exists(), "Runner did not reach the stalled phase")
                pid = int(marker.read_text())
                started = time.monotonic()
                source.stop()
                self.assertTrue(source.join(1.5), "Cancellation left the source thread running")
                self.assertLess(time.monotonic() - started, 1.5)
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)  # Also rejects an unreaped zombie.
                events = source.poll()
                self.assertFalse(any(kind == "error" for kind, _ in events))
                self.assertTrue(any(kind == "disconnected" for kind, _ in events))
            finally:
                source.stop()
                source.join(4)
                if marker.exists():
                    try:
                        os.kill(int(marker.read_text()), 9)
                    except ProcessLookupError:
                        pass

    def test_cancel_unresponsive_startup_reaps_child(self):
        self.run_stalled(True)

    def test_cancel_unresponsive_exchange_reaps_child(self):
        self.run_stalled(False)

    def test_cancel_before_start_does_not_spawn(self):
        spec = importlib.util.spec_from_file_location("cancel_test_bridge", ROOT / "tests/simulation/bridge.py")
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(InterruptedError):
            bridge.Device("nonexistent-runner", "nonexistent-elf", cancel=cancel)


if __name__ == "__main__":
    unittest.main()
