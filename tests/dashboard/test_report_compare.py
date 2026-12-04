import copy
import json
from pathlib import Path
import tempfile
import unittest

from test_acceptance_batch import completed
from report_compare import compare, main
from test_batch_archive import batch_fixture


class ComparisonTests(unittest.TestCase):
    def test_batch_missing_and_contradictory_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            path, data = batch_fixture(parent)
            self.assertEqual(compare(path, path)["verdict"], "passed")
            missing = copy.deepcopy(data)
            missing["status"] = "cancelled"
            missing["runs"].pop()
            candidate = parent / "missing.json"
            candidate.write_text(json.dumps(missing))
            self.assertFalse(compare(path, candidate)["comparable"])
            data["runs"][0]["passed_steps"] = 1
            data["runs"][0]["applicable_steps"] = 1
            candidate.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "contradicts batch"):
                compare(path, candidate)

    def test_same_plan_and_artifact_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            run = completed(parent)
            original = run.directory / "report.json"
            other = parent / "other.json"
            data = json.loads(original.read_text())
            data["elf_sha256"] = "a" * 64
            other.write_text(json.dumps(data))
            result = compare(original, other)
            self.assertTrue(result["comparable"])
            self.assertTrue(result["artifacts_changed"])
            self.assertEqual(result["verdict"], "passed")
            self.assertTrue(all(row["outcome"] == "unchanged" for row in result["rows"]))

    def test_incomplete_candidate_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            run = completed(parent)
            original = run.directory / "report.json"
            data = json.loads(original.read_text())
            data["status"] = "cancelled"
            data["steps"][-1]["status"] = "pending"
            other = parent / "other.json"
            other.write_text(json.dumps(data))
            result = compare(original, other)
            self.assertEqual(result["verdict"], "failed")
            self.assertEqual(result["rows"][-1]["outcome"], "missing_evidence")
            data["status"] = "failed"
            data["steps"][-1]["status"] = "failed"
            other.write_text(json.dumps(data))
            self.assertEqual(compare(original, other)["rows"][-1]["outcome"], "regression")

    def test_different_profiles_and_legacy_plans_are_incomparable(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            first = completed(parent).directory / "report.json"
            second = completed(parent, "uart").directory / "report.json"
            self.assertFalse(compare(first, second)["comparable"])
            data = json.loads(first.read_text())
            data["schema_version"] = 1
            data.pop("plan_sha256")
            legacy = parent / "legacy.json"
            legacy.write_text(json.dumps(data))
            self.assertEqual(compare(first, legacy)["verdict"], "incomparable")

    def test_output_never_overwrites_input(self):
        with tempfile.TemporaryDirectory() as folder:
            run = completed(Path(folder))
            path = run.directory / "report.json"
            saved = path.read_bytes()
            with self.assertRaises(SystemExit) as outcome:
                main([str(path), str(path), "--output", str(path)])
            self.assertEqual(outcome.exception.code, 2)
            self.assertEqual(path.read_bytes(), saved)
