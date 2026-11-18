import csv
import json
import pathlib
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
import session_log as log
GOOD = {"state": 1, "dist": 34.3, "temp": 25.4, "alarm": False, "profile": 0}


class SessionTests(unittest.TestCase):
    def load(self, lines):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "record.jsonl"
            path.write_bytes(lines if isinstance(lines, bytes) else lines.encode())
            return log.load_session(path)

    def test_host_and_raw_logs(self):
        session = self.load('ArduCore v0.8 READY\n' + json.dumps(GOOD) + "\n" + json.dumps(GOOD))
        self.assertEqual(len(session.records), 2)
        self.assertEqual(session.duration, 0.5)
        self.assertTrue(session.estimated_timing)
        self.assertEqual(session.ignored_events, 1)
        wrapped = [{"time": f"2026-11-19T00:00:0{i}+03:00", "type": "telemetry", "data": GOOD} for i in (0, 2)]
        session = self.load("\n".join(map(json.dumps, wrapped)))
        self.assertEqual(session.duration, 2)
        self.assertFalse(session.estimated_timing)

    def test_invalid_input_and_time_corrections(self):
        records = [{"time": f"2026-11-19T00:00:0{i}Z", "type": "telemetry", "data": GOOD} for i in (2, 4, 1)]
        session = self.load("broken\n" + "\n".join(map(json.dumps, records)) + "\n[]\n")
        self.assertEqual(session.invalid_lines, 2)
        self.assertEqual(session.clock_corrections, 1)
        self.assertEqual([r.elapsed for r in session.records], [0, 2, 2.5])
        with self.assertRaises(ValueError):
            self.load('{"state":NaN}\n')

    def test_limits_cancel_and_oversize_line_recovery(self):
        with mock.patch.object(log, "MAX_LINE_BYTES", 150):
            session = self.load(b"x" * 300 + b"\n" + json.dumps(GOOD).encode() + b"\n")
        self.assertEqual(session.invalid_lines, 1)
        with mock.patch.object(log, "MAX_RECORDS", 1), self.assertRaises(ValueError):
            self.load(json.dumps(GOOD) + "\n" + json.dumps(GOOD))
        with mock.patch.object(log, "MAX_FILE_BYTES", 4), self.assertRaises(ValueError):
            self.load(json.dumps(GOOD))
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "log"
            path.write_text(json.dumps(GOOD))
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(InterruptedError):
                log.load_session(path, cancel)

    def test_roundtrip_filter_and_exclusive_exports(self):
        source = log.demo_session(10)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "session.jsonl"
            log.export_records(path, source.records, synthetic=True)
            loaded = log.load_session(path)
            self.assertTrue(loaded.synthetic)
            self.assertEqual(loaded.records, source.records)
            with self.assertRaises(FileExistsError):
                log.export_records(path, source.records)
            csv_path = pathlib.Path(directory) / "session.csv"
            log.export_records(csv_path, source.records, True, "csv")
            with csv_path.open() as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(len(rows), len(source.records) + 1)
        chosen = log.select(source.records, profile=0, state=1)
        self.assertTrue(all(r.data["state"] == 1 for r in chosen))
        self.assertEqual(log.select(source.records, profile=4), [])

    def test_unknown_fields_not_retained(self):
        session = self.load(json.dumps(dict(GOOD, arbitrary={"large": ["data"]})))
        self.assertNotIn("arbitrary", session.records[0].data)

    def test_charts_bounded_extrema_and_gaps(self):
        records = [log.Record(i, dict(GOOD, dist=10 if i % 2 else -1)) for i in range(50000)]
        points = log.chart_segments(records, "dist")
        self.assertLessEqual(sum(map(len, points)), 1000)
        self.assertTrue(all(len(part) == 1 for part in points))
        records = [log.Record(i, dict(GOOD, dist=100 if i == 501 else 10)) for i in range(10000)]
        points = log.chart_segments(records, "dist", 100)
        self.assertIn((501, 100), [point for part in points for point in part])
        masked = log.chart_segments(records, "dist", 100, lambda r: r.elapsed < 100 or r.elapsed > 9000)
        self.assertGreaterEqual(len(masked), 2)

    def test_stats_ignore_unavailable_and_cursor_before_first(self):
        records = [log.Record(1, dict(GOOD, dist=-1)), log.Record(2, GOOD)]
        stats = log.statistics(records)
        self.assertEqual(stats["dist"]["unavailable"], 1)
        self.assertEqual(stats["dist"]["mean"], GOOD["dist"])
        self.assertIsNone(log.current_record(records, [1, 2], 0))
        self.assertEqual(log.current_record(records, [1, 2], 2), records[-1])

    def test_playback_clock_pause_speed_seek_and_end(self):
        now = [0.0]
        replay = log.Playback(10, lambda: now[0])
        replay.play(); now[0] = 2
        self.assertEqual(replay.tick(), 2)
        replay.set_speed(2); now[0] = 3
        self.assertEqual(replay.tick(), 4)
        replay.pause(); now[0] = 100
        self.assertEqual(replay.tick(), 4)
        replay.seek(9); replay.play(); now[0] = 101
        self.assertEqual(replay.tick(), 10)
        self.assertFalse(replay.playing)
        replay.play()
        self.assertEqual(replay.position, 0)
        with self.assertRaises(ValueError):
            replay.seek(float("nan"))
        with self.assertRaises(ValueError):
            replay.set_speed(3)


if __name__ == "__main__":
    unittest.main()
