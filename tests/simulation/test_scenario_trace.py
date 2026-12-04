import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scenario_session import ScenarioSession, read_trace, validate_operation
from scenario_runs import StopFlag, run_scenario, replay


def failing_exercise(session, _profile, _parameters):
    session.expect({"state": 1}, "deliberate failure")


class FakeDevice:
    closed = 0

    def __init__(self, *args, **kwargs):
        self.records, self.raw = [], bytearray()

    def latest(self):
        return {"state": 0}

    def close(self):
        FakeDevice.closed += 1


class ScenarioLifecycleTests(unittest.TestCase):
    def test_cancellation_after_final_check_is_not_passed(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("scenario_session.Device", FakeDevice):
            root = Path(folder)
            runner, elf = root / "runner", root / "image"
            runner.write_bytes(b"runner"); elf.write_bytes(b"firmware")
            stop = StopFlag()
            def final_check(session, _profile, _parameters):
                session.expect({"state": 0}, "final check")
                stop.set()
            result = run_scenario("test", runner, elf, "full", {}, root / "result.json", stop, final_check)
            self.assertEqual(result["status"], "cancelled")

    def test_passing_prefix_of_failed_trace_is_not_reproduced(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("scenario_session.Device", FakeDevice):
            root = Path(folder)
            runner, elf = root / "runner", root / "image"
            runner.write_bytes(b"runner"); elf.write_bytes(b"firmware")
            session = ScenarioSession(runner, elf, root / "prefix.jsonl", {"profile": "full"}, StopFlag())
            session.open()
            session.expect({"state": 0}, "passing prefix")
            session.finish("failed", "Failure after this recorded prefix")
            result = replay(runner, elf, session.path, root / "result.json", StopFlag())
            self.assertEqual(result["status"], "failed")
            self.assertFalse(result["reproduced_failure"])

    def test_trace_budget_preserves_a_valid_terminal_count(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("scenario_session.Device", FakeDevice), mock.patch("scenario_session.MAX_TRACE_BYTES", 3000):
            root = Path(folder)
            runner, elf = root / "runner", root / "image"
            runner.write_bytes(b"runner"); elf.write_bytes(b"firmware")
            session = ScenarioSession(runner, elf, root / "limited.jsonl", {"profile": "full"}, StopFlag())
            session.open()
            with self.assertRaisesRegex(ValueError, "16 MiB"):
                for _ in range(100):
                    session.expect({"state": 0}, "budget probe")
            session.finish("failed", "journal budget reached")
            metadata, operations, terminal = read_trace(session.path)
            self.assertEqual(terminal["operations"], len(operations))
            self.assertGreater(len(operations), 0)

    def test_failure_is_persisted_and_reproducible(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("scenario_session.Device", FakeDevice):
            root = Path(folder)
            runner, elf = root / "runner", root / "image"
            runner.write_bytes(b"runner"); elf.write_bytes(b"firmware")
            report = root / "failure.json"
            result = run_scenario("test", runner, elf, "full", {}, report, StopFlag(), failing_exercise)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["assertions"], 0)
            trace = report.with_suffix(".trace.jsonl")
            self.assertEqual(read_trace(trace)[2]["failed_operation"], 1)
            result = replay(runner, elf, trace, root / "replayed.json", StopFlag())
            self.assertEqual(result["status"], "failed")
            self.assertTrue(result["reproduced_failure"])
            self.assertGreaterEqual(FakeDevice.closed, 2)

    def test_cancelled_and_changed_artifacts_never_pass(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("scenario_session.Device", FakeDevice):
            root = Path(folder)
            runner, elf = root / "runner", root / "image"
            runner.write_bytes(b"runner"); elf.write_bytes(b"firmware")
            stop = StopFlag(); stop.set()
            report = root / "cancelled.json"
            result = run_scenario("test", runner, elf, "full", {}, report, stop, failing_exercise)
            self.assertEqual(result["status"], "cancelled")
            trace = report.with_suffix(".trace.jsonl")
            self.assertEqual(read_trace(trace)[2]["status"], "cancelled")
            elf.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "hashes differ"):
                replay(runner, elf, trace, root / "must-not-exist.json", StopFlag())
            self.assertFalse((root / "must-not-exist.json").exists())


class TraceValidationTests(unittest.TestCase):
    def rows(self):
        return [{"kind": "simavr_scenario_trace", "schema_version": 1, "profile": "full",
                 "runner_sha256": "a" * 64, "firmware_sha256": "b" * 64},
                {"op": "expect", "seq": 1, "expected": {"state": 1}},
                {"op": "end", "status": "passed", "operations": 1, "failed_operation": None}]

    def load(self, rows):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            return read_trace(path)

    def test_complete_trace(self):
        self.assertEqual(self.load(self.rows())[2]["status"], "passed")

    def test_partial_trace_never_passes(self):
        with self.assertRaises(ValueError):
            self.load(self.rows()[:-1])

    def test_sequences_counts_and_missing_assertions(self):
        for mutation in ("sequence", "count", "assertion", "hash", "profile", "boolean"):
            rows = self.rows()
            if mutation == "sequence": rows[1]["seq"] = 2
            if mutation == "count": rows[-1]["operations"] = 2
            if mutation == "assertion": rows[1] = {"op": "run", "seq": 1, "us": 100}
            if mutation == "hash": rows[0]["runner_sha256"] = "invalid"
            if mutation == "profile": rows[0]["profile"] = "invalid"
            if mutation == "boolean": rows[0]["schema_version"] = True
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.load(rows)

    def test_no_shell_or_arbitrary_bridge_commands(self):
        for command in ("quit", "run 100", "echo 1; touch /tmp/bad", "rx f", "temp 5001", "fe -1"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                validate_operation({"op": "input", "command": command})

    def test_valid_operations_and_failed_terminal(self):
        for command in ("echo 0", "temp 250", "fe 255", "rx 0203000303"):
            validate_operation({"op": "input", "command": command})
        rows = self.rows()
        rows[-1].update(status="failed", failed_operation=1)
        self.assertEqual(self.load(rows)[2]["failed_operation"], 1)
