import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from dashboard_source import VirtualDevice, EventRecorder
import session_log as logs


class SourceTests(unittest.TestCase):
    def test_bounded_events_and_inactive_commands(self):
        source = VirtualDevice("missing", "missing")
        for i in range(1000):
            source.publish("test", i)
        self.assertEqual(source.events.qsize(), 128)
        self.assertEqual(source.dropped, 872)
        self.assertEqual(len(source.poll()), 128)
        self.assertEqual(source.poll(), [])
        with self.assertRaises(RuntimeError):
            source.send(1, 0)
        with self.assertRaises(ValueError):
            source.send(True, 0)
        with self.assertRaises(ValueError):
            source.start()

    def test_capture_provenance_exclusive_create_and_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "capture.jsonl"
            recorder = EventRecorder(path, "simavr")
            recorder.write("telemetry", {"state": 1, "dist": 20, "temp": 25, "alarm": False, "profile": 0})
            recorder.close()
            loaded = logs.load_session(path)
            self.assertEqual(loaded.source, "simavr")
            self.assertFalse(loaded.synthetic)
            with self.assertRaises(FileExistsError):
                EventRecorder(path, "simavr")
            second = EventRecorder(pathlib.Path(directory) / "limit.jsonl", "demo")
            second.bytes_written = 64 * 1024 * 1024
            with self.assertRaises(ValueError):
                second.write("telemetry", {})
            second.close()

    def test_export_preserves_clock_quality(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "out.jsonl"
            logs.export_records(path, logs.demo_session(1).records, source="simavr",
                                estimated_timing=True, clock_corrections=2)
            loaded = logs.load_session(path)
            self.assertTrue(loaded.estimated_timing)
            self.assertEqual(loaded.clock_corrections, 2)
            self.assertEqual(loaded.source, "simavr")

    def test_long_silences_are_not_connected_in_charts(self):
        good = {"state": 1, "dist": 20, "temp": 25, "alarm": False}
        records = [logs.Record(t, good) for t in (0, 1, 60, 61)]
        segments = logs.chart_segments(records, "dist")
        self.assertEqual(segments, [[(0, 20), (1, 20)], [(60, 20), (61, 20)]])

    def test_elapsed_cannot_smuggle_unvalidated_timestamp_to_csv(self):
        event = {"type": "telemetry", "elapsed": 0, "time": "=COMMAND",
                 "data": {"state": 1, "dist": 20, "temp": 25, "alarm": False}}
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "bad.jsonl"
            path.write_text(json.dumps(event))
            with self.assertRaises(ValueError):
                logs.load_session(path)
        with mock.patch.object(pathlib.Path, "is_file", return_value=False):
            with self.assertRaisesRegex(ValueError, "regular file"):
                logs.load_session("/not-a-regular-file")


if __name__ == "__main__":
    unittest.main()
