"""Clock-driven full-profile virtual acceptance run, with bounded evidence."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
import uuid

from dashboard_source import EventRecorder

DEFAULT_OUTPUT = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "arducore/virtual-tests"

# Restoring inputs and RESET are deliberately separate observed steps.
STEPS = (
    ("Normal", "normal", {"state": 1, "dist_min": 25, "temp_min": 1, "temp_max": 33}, .5),
    ("Yakin engel", "near", {"state": 3, "dist_min": 0, "dist_max": 19.9, "temp_min": 1, "temp_max": 33}, .3),
    ("Normal / alarm temizleme", "normal", {"state": 1, "dist_min": 25, "temp_min": 1, "temp_max": 33}, .3),
    ("Yuksek sicaklik", "hot", {"state": 3, "temp_min": 35.1, "dist_min": 25}, .3),
    ("Normal / soguma", "normal", {"state": 1, "dist_min": 25, "temp_min": 1, "temp_max": 33}, .3),
    ("Mesafe kaybi", "distance_loss", {"state": 4, "dist": -1}, .3),
    ("Geri gelme / FAULT kilidi", "normal", {"state": 4, "dist_min": 25, "temp_min": 1, "temp_max": 33}, .8),
    ("Acik RESET / AUTO", "reset", {"state": 1, "dist_min": 25, "temp_min": 1, "temp_max": 33}, .3),
    ("Sicaklik gecersiz", "temperature_loss", {"state": 4, "temp": -1}, .3),
    ("Geri gelme / FAULT kilidi", "normal", {"state": 4, "dist_min": 25, "temp_min": 1, "temp_max": 33}, .8),
    ("Acik RESET / AUTO", "reset", {"state": 1, "dist_min": 25, "temp_min": 1, "temp_max": 33}, .3),
)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            digest.update(block)
    return digest.hexdigest()


def matches(data, expected):
    if data.get("profile") != 0 or data.get("alarm") != (expected["state"] in (3, 4)):
        return False
    for key, value in expected.items():
        if key.endswith("_min"):
            if data.get(key[:-4], -999) < value:
                return False
        elif key.endswith("_max"):
            if data.get(key[:-4], 999) > value:
                return False
        elif data.get(key) != value:
            return False
    return True


class AutomaticTest:
    def __init__(self, source, parent, clock=time.monotonic):
        self.source, self.clock = source, clock
        self.started = clock()
        self.started_utc = datetime.now(timezone.utc).isoformat()
        self.finished_utc = None
        self.status, self.reason = "running", ""
        self.index = -1
        self.marker = None
        self.stable = None
        self.samples = 0
        self.observed = None
        self.deadline = self.started + 8
        self.initial_drops = source.dropped
        self.results = [{"name": name, "action": action, "expected": expected,
                         "status": "pending", "observed": None}
                        for name, action, expected, hold in STEPS]
        self.provenance = {"runner_sha256": sha(source.runner), "elf_sha256": sha(source.elf)}
        self.directory = Path(parent) / ("arducore-test-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        self.directory.mkdir()
        self.recorder = EventRecorder(self.directory / "telemetry.jsonl", "simavr")
        try:
            self.save()
        except OSError:
            self.recorder.close()
            raise

    @property
    def active(self):
        return self.status == "running"

    def save(self):
        report = {"kind": "virtual_acceptance_run", "source": "simavr",
                  "hardware_verified": False, "profile": "full",
                  "started_utc": self.started_utc, "finished_utc": self.finished_utc,
                  "status": self.status, "reason": self.reason,
                  "duration_seconds": round(self.clock() - self.started, 3),
                  "queue_drops": self.source.dropped - self.initial_drops,
                  **self.provenance, "steps": self.results}
        temporary = self.directory / "report.json.tmp"
        temporary.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        temporary.replace(self.directory / "report.json")

    def finish(self, status, reason=""):
        if not self.active:
            return
        if status == "passed" and (self.index != len(STEPS) or
                                    not all(item["status"] == "passed" for item in self.results) or
                                    self.source.dropped != self.initial_drops):
            status, reason = "failed", "Incomplete or dropped step evidence"
        self.status, self.reason = status, reason
        self.finished_utc = datetime.now(timezone.utc).isoformat()
        if 0 <= self.index < len(self.results) and self.results[self.index]["status"] == "running":
            self.results[self.index].update(status=status if status == "cancelled" else "failed",
                                            reason=reason, observed=self.observed)
        try:
            self.recorder.write("automatic_result", {"status": status, "reason": reason,
                                                    "queue_drops": self.source.dropped - self.initial_drops})
        except (OSError, ValueError) as exc:
            self.status, self.reason = "failed", "Capture failure: " + str(exc)
        finally:
            try:
                self.recorder.close()
            except OSError as exc:
                self.status, self.reason = "failed", "Capture close failure: " + str(exc)
        try:
            self.save()
        except (OSError, ValueError) as exc:
            self.status, self.reason = "failed", "Report write failure: " + str(exc)

    def cancel(self):
        self.finish("cancelled", "User stopped the virtual test")

    def next_step(self):
        self.index += 1
        if self.index == len(STEPS):
            self.finish("passed")
            return
        self.marker = self.stable = self.observed = None
        self.samples = 0
        self.deadline = self.clock() + 8
        self.results[self.index]["status"] = "running"
        try:
            action = STEPS[self.index][1]
            if action == "reset":
                self.source.send(255)
            else:
                self.source.apply_scenario(action)
            self.recorder.write("automatic_step", {"index": self.index, **self.results[self.index]})
            self.save()
        except (OSError, ValueError, RuntimeError) as exc:
            self.finish("failed", "Step dispatch/storage failure: " + str(exc))

    def tick(self):
        if not self.active:
            return
        if self.source.dropped != self.initial_drops:
            self.finish("failed", "Source queue dropped events; evidence is incomplete")
        elif self.clock() >= self.deadline:
            self.finish("failed", "Timed out waiting for transport marker and fresh matching telemetry")
        elif self.index < 0 and self.source.profile is not None:
            if self.source.profile != 0:
                self.finish("failed", "Automatic test requires the full profile")
            else:
                self.next_step()

    def feed(self, kind, data):
        if not self.active:
            return
        if self.clock() >= self.deadline or self.source.dropped != self.initial_drops:
            self.tick()
            if not self.active:
                return
        try:
            self.recorder.write(kind, data)
        except (OSError, ValueError) as exc:
            self.finish("failed", "Capture failure: " + str(exc))
            return
        if kind in ("invalid", "error", "disconnected"):
            self.finish("failed", "Virtual source event: " + kind)
            return
        if self.index < 0:
            return
        name, action, expected, hold = STEPS[self.index]
        if self.marker is None:
            if ((kind == "scenario" and action != "reset" and data.get("name") == action) or
                (kind == "sent" and action == "reset" and data.get("command") == 255)):
                self.marker = self.clock()
            return
        if kind != "telemetry" or self.clock() - self.marker < .2:
            return
        self.observed = dict(data)
        if not matches(data, expected):
            self.stable, self.samples = None, 0
            return
        if self.stable is None:
            self.stable = self.clock()
        self.samples += 1
        if self.samples >= 2 and self.clock() - self.stable >= hold:
            self.results[self.index].update(status="passed", observed=self.observed,
                                            matching_samples=self.samples,
                                            elapsed_seconds=round(self.clock() - self.started, 3))
            self.next_step()
