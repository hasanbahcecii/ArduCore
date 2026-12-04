"""Common lifecycle for accelerated scenarios: partial evidence and signal cleanup."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

from scenario_session import ScenarioSession, PROFILES, sha, read_trace, check


class StopFlag:
    def __init__(self, seconds=3600):
        self.requested = False
        self.deadline = time.monotonic() + seconds

    def set(self):
        self.requested = True

    def is_set(self):
        return self.requested or time.monotonic() >= self.deadline

    def reason(self):
        return "Interrupted by signal" if self.requested else "Wall time limit reached"


def save(path, data):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def prepare_report(path):
    path = Path(path)
    if path.exists() or path.with_suffix(".json.tmp").exists() or path.with_suffix(".trace.jsonl").exists():
        raise FileExistsError("Use a fresh report path; existing evidence is not overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def run_scenario(kind, runner, elf, profile, parameters, report, stop, exercise, plan_hash=None):
    if profile not in PROFILES:
        raise ValueError("Unknown simulation profile")
    report = prepare_report(report)
    hashes = {"runner_sha256": sha(runner), "firmware_sha256": sha(elf)}
    definition = sha(Path(exercise.__code__.co_filename))
    plan_hash = plan_hash or hashlib.sha256(json.dumps(
        {"kind": kind, "profile": profile, "parameters": parameters, "definition_sha256": definition},
        sort_keys=True).encode()).hexdigest()
    data = {"kind": kind, "schema_version": 2, "source": "simavr", "profile": profile,
            "status": "running", "reason": "", "parameters": parameters, "plan_sha256": plan_hash,
            "definition_sha256": definition, **hashes, "hardware_accessed": False, "gpu_used": False,
            "started_utc": datetime.now(timezone.utc).isoformat()}
    save(report, data)
    started = time.monotonic()
    session = None
    status, reason = "failed", "Scenario did not complete"
    try:
        metadata = dict(parameters, scenario_kind=kind, profile=profile, plan_sha256=plan_hash)
        session = ScenarioSession(runner, elf, report.with_suffix(".trace.jsonl"), metadata, stop)
        session.open()
        exercise(session, profile, parameters)
        if stop.is_set():
            raise InterruptedError(stop.reason())
        if not session.checks:
            raise AssertionError("Scenario contains no successful checks")
        status, reason = "passed", ""
    except (OSError, ValueError, RuntimeError, AssertionError, InterruptedError) as exc:
        status = "cancelled" if stop.is_set() else "failed"
        reason = stop.reason() if stop.is_set() else str(exc)
    finally:
        if session:
            try:
                session.finish(status, reason)
            except (OSError, RuntimeError) as exc:
                session.status, session.reason = "failed", "Trace/source cleanup failure: " + str(exc)
            data.update(status=session.status, reason=session.reason[:2000],
                        assertions=session.checks, operations=session.operations,
                        telemetry_lines=session.telemetry_lines, last_operation=session.last_operation,
                        last_observed=session.last_observed, final_telemetry=session.last_telemetry,
                        metrics=session.last_metrics, memory=session.last_memory,
                        notes=session.notes, trace_file=session.path.name)
            try:
                data["trace_sha256"] = sha(session.path)
            except OSError:
                data["status"], data["reason"] = "failed", "Trace file unavailable"
            data["simulated_seconds"] = session.last_metrics.get("cycles", 0) / 16000000
        else:
            data.update(status=status, reason=reason[:2000], assertions=0, operations=0)
        data["finished_utc"] = datetime.now(timezone.utc).isoformat()
        data["wall_seconds"] = round(time.monotonic() - started, 4)
        save(report, data)
    return data


def replay(runner, elf, trace, report, stop, allow_artifact_change=False):
    metadata, operations, terminal = read_trace(trace)  # Validate the entire journal before executing.
    changed = sha(runner) != metadata["runner_sha256"] or sha(elf) != metadata["firmware_sha256"]
    if changed and not allow_artifact_change:
        raise ValueError("Trace artifact hashes differ; use --allow-artifact-change explicitly for a new build")
    def exercise(session, profile, parameters):
        session.notes.update(original_status=terminal["status"], original_trace_sha256=sha(trace),
                             faithful_artifacts=not changed, original_failed_operation=terminal.get("failed_operation"))
        for operation in operations:
            session.perform(operation)
        if terminal["status"] != "passed":
            raise AssertionError("Original trace was failed/cancelled; no original failure was reproduced")
        session.metrics()
    result = run_scenario("simavr_trace_replay", runner, elf, metadata["profile"],
                          {"original_trace_sha256": sha(trace)}, report, stop, exercise,
                          plan_hash=metadata.get("plan_sha256"))
    reproduced = False
    operation = result.get("last_operation") or {}
    if (terminal["status"] == "failed" and result["status"] == "failed" and
        result.get("operations") == terminal.get("failed_operation") and
        operation.get("op") in ("expect", "metrics_expect", "memory_expect") and
        isinstance(result.get("last_observed"), dict)):
        try:
            check(result["last_observed"], operation["expected"])
        except AssertionError:
            reproduced = True
    result["reproduced_failure"] = reproduced
    result["faithful_artifacts"] = not changed
    save(Path(report), result)
    return result
