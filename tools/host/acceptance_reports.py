"""Bounded, nonexecuting reader for recorded acceptance evidence."""
from dataclasses import dataclass
import json
import hashlib
import math
from pathlib import Path

from acceptance_plan import COMMANDS, PROFILES
from automatic_test import matches, sha
from session_log import canonical
from validation_reports import digest

MAX_BYTES = 1024 * 1024
STATUSES = {"running", "pending", "passed", "failed", "cancelled"}
EXPECTED_KEYS = {"state", "profile", "dist", "dist_min", "dist_max", "temp", "temp_min", "temp_max"}


def text(value, limit=2000):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid report text")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("Invalid report text encoding") from exc
    return value


def integer(value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Invalid report count")
    return value


def finite(value, maximum=86400):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError("Invalid report number")
    return value


@dataclass
class RecordedRun:
    profile: str
    status: str
    reason: str
    results: list
    skipped: list
    provenance: dict
    directory: Path
    path: Path
    plan_sha256: str = ""
    telemetry_sha256: str = ""
    active: bool = False
    index: int = -1
    observed: object = None

    def capture(self):
        path = self.path.with_name("telemetry.jsonl")
        if path.is_symlink() or not path.is_file():
            raise ValueError("Associated telemetry must be a regular file beside the report")
        if path.stat().st_size > 64 * 1024 * 1024:
            raise ValueError("Associated telemetry exceeds 64 MiB")
        if self.telemetry_sha256 and sha(path) != self.telemetry_sha256:
            raise ValueError("Telemetry SHA-256 does not match the recorded evidence")
        return path


def read_document(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("Report must be a regular file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Report exceeds 1 MiB")
    try:
        def reject_constant(value):
            raise ValueError("Non-finite JSON number")
        data = json.loads(raw, parse_constant=reject_constant)
        if not isinstance(data, dict):
            raise ValueError("Report must be an object")
        return data
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Malformed report JSON") from exc


def load_acceptance(path):
    path = Path(path)
    try:
        data = read_document(path)
        version = data.get("schema_version", 1)
        if type(version) is not int or version not in (1, 2):
            raise ValueError("Unsupported report schema")
        if data["kind"] != "virtual_acceptance_run" or data["source"] != "simavr" or data["hardware_verified"] is not False:
            raise ValueError("Not recorded virtual acceptance evidence")
        profile = data["profile"]
        if profile not in PROFILES or (version == 1 and profile != "full"):
            raise ValueError("Invalid report profile")
        identity = PROFILES.index(profile)
        status = data["status"]
        if status not in STATUSES - {"pending"}:
            raise ValueError("Invalid overall report status")
        reason = text(data["reason"])
        drops = integer(data["queue_drops"], 2147483647)
        finite(data["duration_seconds"])
        provenance = {key: digest(data[key]) for key in ("runner_sha256", "elf_sha256")}
        plan_hash = digest(data["plan_sha256"]) if data.get("plan_sha256") else ""
        capture_hash = digest(data["telemetry_sha256"]) if data.get("telemetry_sha256") else ""
        rows = data["steps"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
            raise ValueError("Expected 1..64 steps")
        if version == 2 and (not plan_hash or not all(isinstance(item, dict) and "hold_seconds" in item for item in rows)):
            raise ValueError("Version 2 reports require complete plan definitions and a plan hash")
        if version == 2 and status == "passed" and not capture_hash:
            raise ValueError("Passed version 2 reports require a telemetry hash")
        results = []
        previous_elapsed = 0
        for item in rows:
            name = text(item["name"], 160)
            action = text(item["action"], 64)
            expected = item["expected"]
            outcome = item["status"]
            if outcome not in STATUSES or not isinstance(expected, dict) or not expected.keys() <= EXPECTED_KEYS:
                raise ValueError("Invalid recorded step")
            integer(expected["state"], 4)
            if "profile" in expected and integer(expected["profile"], 5) != identity:
                raise ValueError("Step profile contradicts report profile")
            for key, value in expected.items():
                if key not in ("state", "profile"):
                    if type(value) not in (int, float) or not math.isfinite(value) or not -1 <= value <= 400:
                        raise ValueError("Invalid expected measurement")
            observed = canonical(item["observed"]) if item.get("observed") is not None else None
            if outcome == "passed":
                if observed is None or observed.get("profile") != identity or not matches(observed, expected):
                    raise ValueError("Passed step contradicts its observed telemetry")
                if integer(item["matching_samples"], 1000000) < 2:
                    raise ValueError("Passed step needs at least two matching samples")
                elapsed = finite(item["elapsed_seconds"])
                if elapsed < previous_elapsed:
                    raise ValueError("Step times moved backwards")
                previous_elapsed = elapsed
            results.append({"name": name, "action": action, "expected": expected,
                            "status": "incomplete" if outcome == "running" else outcome,
                            "observed": observed})
        skipped = data.get("skipped", [])
        if not isinstance(skipped, list) or len(skipped) > 16:
            raise ValueError("Invalid skipped groups")
        skipped = [{"name": text(item["name"], 160), "reason": text(item["reason"], 500),
                    "status": item["status"]} for item in skipped]
        if any(item["status"] != "skipped" for item in skipped):
            raise ValueError("Unsupported step groups must remain skipped")
        if plan_hash and all("hold_seconds" in item for item in rows):
            definitions = []
            for item in rows:
                hold = finite(item["hold_seconds"], 60)
                if not hold:
                    raise ValueError("Missing step hold duration")
                definitions.append((item["name"], item["action"], item["expected"], hold))
            actual = hashlib.sha256(json.dumps({"steps": definitions, "skipped": skipped}, sort_keys=True).encode()).hexdigest()
            if actual != plan_hash:
                raise ValueError("Recorded plan SHA-256 does not match its definitions")
        if status == "passed" and (drops or any(item["status"] != "passed" for item in results)):
            raise ValueError("Passed report has incomplete or dropped evidence")
        return RecordedRun(profile, "incomplete" if status == "running" else status, reason, results, skipped,
                           provenance, path.parent, path, plan_hash, capture_hash)
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError, UnicodeError) as exc:
        raise ValueError("Malformed acceptance report") from exc
