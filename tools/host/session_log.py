"""Bounded telemetry loading, filtering, statistics and clock-driven replay."""
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
import csv
import json
import math
import time
import arducore_host as host

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_LINE_BYTES = 16384
MAX_RECORDS = 50000
MAX_DURATION = 366 * 86400
KEYS = ("state", "dist", "temp", "alarm", "profile", "rx_errors",
        "tx_dropped", "rejected", "reset_flags")


@dataclass(frozen=True)
class Record:
    elapsed: float
    data: dict
    time: str = ""


@dataclass
class Session:
    records: list = field(default_factory=list)
    name: str = ""
    synthetic: bool = False
    estimated_timing: bool = False
    invalid_lines: int = 0
    ignored_events: int = 0
    clock_corrections: int = 0
    source: str = "recording"
    queue_drops: int = 0

    @property
    def duration(self):
        return self.records[-1].elapsed if self.records else 0.0


def canonical(payload):
    # Reuse the established CLI schema; retain only bounded known fields.
    valid = host.telemetry(json.dumps(payload, allow_nan=False))
    return {key: valid[key] for key in KEYS if key in valid}


def timestamp(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("Missing or invalid timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return parsed.timestamp()


def load_session(path, cancel=None):
    """Stream JSONL, bounded by file/line/record limits. Ignore malformed lines."""
    path = Path(path)
    if not path.is_file():
        raise ValueError("Recording must be a regular file")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Recording exceeds the 64 MiB file limit")
    session = Session(name=path.name)
    first_time = None
    offset = 0.0
    total_bytes = 0
    with path.open("rb") as source:
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Recording load cancelled")
            line = source.readline(MAX_LINE_BYTES + 1)
            if not line:
                break
            total_bytes += len(line)
            if total_bytes > MAX_FILE_BYTES:
                raise ValueError("Recording exceeds the 64 MiB file limit")
            if len(line) > MAX_LINE_BYTES:
                session.invalid_lines += 1
                while not line.endswith(b"\n"):
                    line = source.readline(MAX_LINE_BYTES + 1)
                    total_bytes += len(line)
                    if total_bytes > MAX_FILE_BYTES:
                        raise ValueError("Recording exceeds the 64 MiB file limit")
                    if not line:
                        break
                continue
            if not line.strip():
                continue
            try:
                text = line.decode("utf-8")
                if text.startswith("ArduCore "):
                    session.ignored_events += 1
                    continue
                event = json.loads(text)
                if not isinstance(event, dict):
                    raise ValueError("Expected a JSON object")
                if "type" in event:
                    kind = event.get("type")
                    if kind in ("demo", "synthetic"):
                        session.synthetic = True
                        session.source = "demo"
                    if kind == "metadata":
                        metadata = event.get("data", {})
                        session.synthetic |= metadata.get("synthetic") is True
                        session.estimated_timing |= metadata.get("estimated_timing") is True
                        drops = metadata.get("queue_drops", 0)
                        if type(drops) is int and 0 <= drops <= 2147483647:
                            session.queue_drops = max(session.queue_drops, drops)
                        corrections = metadata.get("clock_corrections", 0)
                        if type(corrections) is int and 0 <= corrections <= MAX_RECORDS:
                            session.clock_corrections = max(session.clock_corrections, corrections)
                        if metadata.get("source") in ("simavr", "demo"):
                            session.source = metadata["source"]
                        if session.synthetic:
                            session.source = "demo"
                    if kind == "invalid":
                        session.invalid_lines += 1
                    if kind != "telemetry":
                        session.ignored_events += 1
                        continue
                    payload = event.get("data")
                    event_time = event.get("time", "")
                else:
                    payload, event_time = event, ""
                data = canonical(payload)
                if event_time:
                    timestamp(event_time)  # Validate even with explicit elapsed time.
                previous = session.duration
                if "elapsed" in event:
                    elapsed = event["elapsed"]
                    if type(elapsed) not in (int, float) or not math.isfinite(elapsed):
                        raise ValueError("Invalid elapsed time")
                    elapsed = float(elapsed)
                    if not 0 <= elapsed <= MAX_DURATION:
                        raise ValueError("Elapsed time out of range")
                    if session.records and elapsed < previous:
                        raise ValueError("Elapsed time moved backwards")
                elif event_time:
                    now = timestamp(event_time)
                    if first_time is None:
                        first_time = now
                    elapsed = now - first_time + offset
                    if session.records and elapsed < previous:
                        offset += previous + 0.5 - elapsed
                        elapsed = previous + 0.5
                        session.clock_corrections += 1
                else:
                    elapsed = previous + 0.5 if session.records else 0.0
                    session.estimated_timing = True
                if not 0 <= elapsed <= MAX_DURATION:
                    raise ValueError("Recording duration out of range")
                if len(session.records) >= MAX_RECORDS:
                    raise ValueError("Recording exceeds the 50000 telemetry record limit")
                session.records.append(Record(elapsed, data, event_time if isinstance(event_time, str) else ""))
            except (UnicodeError, TypeError, AttributeError, OverflowError, RecursionError, ValueError) as exc:
                if "50000 telemetry record limit" in str(exc):
                    raise
                session.invalid_lines += 1
    if not session.records:
        raise ValueError("No valid telemetry records found")
    return session


def select(records, profile=None, state=None, alarms_only=False):
    return [record for record in records
            if (profile is None or record.data.get("profile") == profile)
            and (state is None or record.data["state"] == state)
            and (not alarms_only or record.data["alarm"])]


def statistics(records):
    result = {"records": len(records), "alarm_records": sum(r.data["alarm"] for r in records)}
    for key in ("dist", "temp"):
        values = [r.data[key] for r in records if r.data[key] >= 0]
        result[key] = {"valid": len(values), "unavailable": len(records) - len(values),
                       "min": min(values) if values else None,
                       "max": max(values) if values else None,
                       "mean": sum(values) / len(values) if values else None}
    return result


def export_records(path, records, synthetic=False, format="jsonl", source="recording",
                   estimated_timing=False, clock_corrections=0, queue_drops=0):
    """Exclusive-create exports; captured command events are never executed."""
    if format not in ("jsonl", "csv"):
        raise ValueError("Export format must be jsonl or csv")
    path = Path(path)
    with path.open("x", encoding="utf-8", newline="") as output:
        if format == "csv":
            writer = csv.writer(output)
            writer.writerow(("elapsed_s", "time", "synthetic", "source", "estimated_timing", "clock_corrections", "queue_drops") + KEYS)
            for record in records:
                writer.writerow((f"{record.elapsed:.6f}", record.time, synthetic, source, estimated_timing, clock_corrections, queue_drops)
                                + tuple(record.data.get(key, "") for key in KEYS))
        else:
            output.write(json.dumps({"type": "metadata", "data": {"synthetic": synthetic, "source": source,
                                                                 "estimated_timing": estimated_timing,
                                                                 "clock_corrections": clock_corrections, "queue_drops": queue_drops}}) + "\n")
            for record in records:
                output.write(json.dumps({"type": "telemetry", "time": record.time,
                                         "elapsed": record.elapsed, "data": record.data},
                                        allow_nan=False) + "\n")


def demo_session(duration=180.0):
    records = []
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    alarm = False
    for index in range(int(duration * 2) + 1):
        t = index / 2
        dist = round(36 + 23 * math.sin(t / 16), 1)
        temp = round(28 + 9 * math.sin(t / 25 - 0.6), 1)
        unavailable = 114 <= t <= 122
        if unavailable:
            dist = -1.0
            state = 4
        else:
            if dist < 20 or temp > 35:
                alarm = True
            elif dist >= 25 and temp <= 33:
                alarm = False
            state = 3 if alarm else 1
        records.append(Record(t, {"state": state, "dist": dist, "temp": temp,
                                 "alarm": state in (3, 4), "profile": 0, "rx_errors": 0,
                                 "tx_dropped": 0, "rejected": 0, "reset_flags": 0},
                              (base + timedelta(seconds=t)).isoformat()))
    return Session(records, "ArduCore demo", synthetic=True, source="demo")


class Playback:
    def __init__(self, duration=0.0, clock=time.monotonic):
        self.duration = max(0.0, duration)
        self.position = 0.0
        self.speed = 1.0
        self.playing = False
        self.clock = clock
        self.last_tick = clock()

    def tick(self):
        now = self.clock()
        delta = max(0.0, now - self.last_tick)
        self.last_tick = now
        if self.playing:
            self.position = min(self.duration, self.position + delta * self.speed)
            if self.position >= self.duration:
                self.playing = False
        return self.position

    def play(self):
        self.tick()
        if self.position >= self.duration:
            self.position = 0.0
        self.playing = self.duration > 0

    def pause(self):
        self.tick()
        self.playing = False

    def seek(self, position):
        if not math.isfinite(position):
            raise ValueError("Position must be finite")
        self.tick()
        self.position = max(0.0, min(self.duration, position))

    def set_speed(self, speed):
        if speed not in (0.25, 0.5, 1, 2, 4, 8):
            raise ValueError("Unsupported replay speed")
        self.tick()
        self.speed = float(speed)


def current_record(records, times, position):
    index = bisect_right(times, position) - 1
    return records[index] if index >= 0 else None


def chart_segments(records, key, max_points=1000, predicate=None, gap_seconds=2.0):
    """Bounded, extrema-preserving plots; never connect across missing data."""
    if max_points < 4:
        raise ValueError("Plot budget must be at least four points")
    bucket_size = max(1, math.ceil(len(records) / max(1, max_points // 4)))
    output, current = [], []
    for start in range(0, len(records), bucket_size):
        bucket = records[start:start + bucket_size]
        valid = [(i, record) for i, record in enumerate(bucket)
                 if record.data[key] >= 0 and (predicate is None or predicate(record))]
        if not valid:
            if current:
                output.append(current)
                current = []
            continue
        indices = {0, len(valid) - 1,
                   min(range(len(valid)), key=lambda i: valid[i][1].data[key]),
                   max(range(len(valid)), key=lambda i: valid[i][1].data[key])}
        points = [(valid[i][1].elapsed, valid[i][1].data[key]) for i in sorted(indices)]
        internal_gap = any(bucket[i].elapsed - bucket[i - 1].elapsed > gap_seconds for i in range(1, len(bucket)))
        if len(valid) != len(bucket) or internal_gap:
            if current:
                output.append(current)
                current = []
            output.extend([[point] for point in points])
        else:
            if current and points[0][0] - current[-1][0] > gap_seconds:
                output.append(current)
                current = []
            current.extend(points)
    if current:
        output.append(current)
    return output
