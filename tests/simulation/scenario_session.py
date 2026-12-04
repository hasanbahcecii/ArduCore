"""Bounded, validated journal of operations on a local instruction simulator."""
import hashlib
import json
import math
from pathlib import Path
import re

from bridge import Device

PROFILES = ("full", "uart", "distance", "temperature", "buzzer", "servo")
MAX_TRACE_BYTES = 16 * 1024 * 1024
MAX_OPERATIONS = 100000
TELEMETRY_FIELDS = {"state", "profile", "alarm", "dist", "temp", "rx_errors", "tx_dropped", "rejected", "reset_flags"}
METRIC_FIELDS = {"cycles", "boots", "buzzer", "pulses", "ddrb", "ddrd", "adc_irq_enabled", "pcint_enabled",
                 "last_boot_cycle", "ocr1a", "top", "width_min", "width_max", "period_min", "period_max", "adc_triggers"}
MEMORY_FIELDS = {"sram_bytes", "static_bytes", "static_end", "minimum_sp_pc", "minimum_sp",
                 "observed_stack_bytes", "minimum_gap_bytes", "watermark_untouched_bytes", "watermark_changed_span"}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            digest.update(block)
    return digest.hexdigest()


def integer(value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Invalid trace integer")
    return value


def validate_expected(expected, fields):
    if not isinstance(expected, dict) or not 1 <= len(expected) <= 32:
        raise ValueError("Invalid trace expectations")
    for key, value in expected.items():
        base = key.removesuffix("_min").removesuffix("_max")
        if base not in fields:
            raise ValueError("Unknown expected field: " + key)
        if base == "alarm":
            if key != "alarm" or type(value) is not bool:
                raise ValueError("Invalid alarm expectation")
        elif type(value) not in (int, float) or not math.isfinite(value) or not -1 <= value <= 2**64:
            raise ValueError("Invalid expected number")


def _validate_operation(operation):
    if not isinstance(operation, dict):
        raise ValueError("Trace operation must be an object")
    kind = operation.get("op")
    allowed = {"op", "seq", "label"}
    if "label" in operation and (not isinstance(operation["label"], str) or len(operation["label"]) > 160):
        raise ValueError("Invalid operation label")
    if kind == "run":
        allowed.add("us")
        integer(operation["us"], 60000000)
    elif kind == "command":
        allowed.update(("command", "data"))
        integer(operation["command"], 255)
        integer(operation["data"], 255)
    elif kind == "input":
        allowed.add("command")
        command = operation["command"]
        if not isinstance(command, str):
            raise ValueError("Invalid bridge input")
        match = re.fullmatch(r"(echo|temp|fe) ([0-9]+)", command)
        wire = re.fullmatch(r"rx ([0-9a-f]+)", command)
        if match:
            limit = {"echo": 100000, "temp": 5000, "fe": 255}[match[1]]
            integer(int(match[2]), limit)
        elif not wire or len(wire[1]) > 4096 or len(wire[1]) % 2:
            raise ValueError("Unsupported bridge input; no raw command execution")
    elif kind in ("expect", "metrics_expect", "memory_expect"):
        allowed.add("expected")
        fields = TELEMETRY_FIELDS if kind == "expect" else METRIC_FIELDS if kind == "metrics_expect" else MEMORY_FIELDS
        validate_expected(operation["expected"], fields)
    else:
        raise ValueError("Unknown trace operation")
    if set(operation) - allowed:
        raise ValueError("Unexpected trace operation fields")


def validate_operation(operation):
    try:
        _validate_operation(operation)
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Malformed trace operation") from exc


def check(actual, expected):
    for key, value in expected.items():
        base = key.removesuffix("_min").removesuffix("_max")
        observed = actual.get(base)
        if observed is None or (key.endswith("_min") and observed < value) or (
            key.endswith("_max") and observed > value) or (key == base and observed != value):
            raise AssertionError("Expected %s=%s; observed %s; payload=%s" % (key, value, observed, actual))


class ScenarioSession:
    def __init__(self, runner, elf, trace, metadata, stop):
        self.runner, self.elf, self.stop = Path(runner), Path(elf), stop
        self.path = Path(trace)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        hashes = {"runner_sha256": sha(runner), "firmware_sha256": sha(elf)}
        self.output = self.path.open("x", encoding="utf-8")
        self.bytes = self.operations = self.checks = self.telemetry_lines = self.retained = 0
        self.device = None
        self.last_observed = None
        self.last_telemetry = None
        self.last_metrics = {}
        self.last_memory = {}
        self.notes = {}
        self.last_operation = None
        self.metadata = dict(metadata, kind="simavr_scenario_trace", schema_version=1,
                             **hashes)
        self.status, self.reason = "running", ""
        try:
            self.write(self.metadata)
        except BaseException:
            self.output.close()
            raise

    def write(self, data, terminal=False):
        line = json.dumps(data, allow_nan=False) + "\n"
        size = len(line.encode())
        if self.bytes + size > MAX_TRACE_BYTES - (0 if terminal else 2048):
            raise ValueError("Trace reached the 16 MiB limit")
        self.output.write(line)
        self.output.flush()
        self.bytes += size

    def open(self):
        self.device = Device(self.runner, self.elf, cancel=self.stop)

    def collect(self):
        self.telemetry_lines += len(self.device.records) - self.retained
        if self.device.records:
            self.last_telemetry = dict(self.device.records[-1])
        del self.device.records[:-32]
        self.retained = len(self.device.records)
        self.device.raw.clear()

    def perform(self, operation):
        validate_operation(operation)
        if self.stop.is_set():
            raise InterruptedError("Scenario cancelled")
        if self.operations >= MAX_OPERATIONS:
            raise ValueError("Trace operation limit exceeded")
        operation = dict(operation, seq=self.operations + 1)
        self.write(operation)
        self.operations += 1
        self.last_operation = operation
        self.last_observed = None
        kind = operation["op"]
        try:
            if kind == "run":
                self.device.exchange("run " + str(operation["us"]))
            elif kind == "input":
                self.device.exchange(operation["command"])
            elif kind == "command":
                self.device.command(operation["command"], operation["data"])
            else:
                actual = (self.device.latest() if kind == "expect" else self.device.metrics()
                          if kind == "metrics_expect" else self.device.memory())
                self.last_observed = dict(actual)
                if kind == "metrics_expect":
                    self.last_metrics = actual
                elif kind == "memory_expect":
                    self.last_memory = actual
                check(actual, operation["expected"])
                self.checks += 1
        finally:
            self.collect()

    def run(self, seconds):
        if not math.isfinite(seconds) or not 0 <= seconds <= 60:
            raise ValueError("Simulated run must be in 0..60 seconds")
        self.perform({"op": "run", "us": round(seconds * 1000000)})

    def command(self, command, data=0):
        self.perform({"op": "command", "command": command, "data": data})

    def input(self, command):
        self.perform({"op": "input", "command": command})

    def expect(self, expected, label=""):
        self.perform({"op": "expect", "expected": expected, "label": label})

    def metrics(self):
        result = self.device.metrics()
        self.last_metrics = result
        self.collect()
        return result

    def finish(self, status, reason=""):
        if self.output.closed:
            return
        self.status, self.reason = status, reason
        if self.device:
            try:
                self.device.close()
            except (OSError, RuntimeError) as exc:
                self.status, self.reason = "failed", "Source close failure: " + str(exc)
        try:
            self.write({"op": "end", "status": self.status, "operations": self.operations,
                        "failed_operation": self.operations if self.status == "failed" else None}, terminal=True)
        except (OSError, ValueError) as exc:
            self.status, self.reason = "failed", "Trace finalization failure: " + str(exc)
        finally:
            self.output.close()


def _read_trace(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > MAX_TRACE_BYTES:
        raise ValueError("Trace must be a regular file of at most 16 MiB")
    rows = []
    total = 0
    with path.open("rb") as stream:
        while True:
            line = stream.readline(16385)
            if not line:
                break
            total += len(line)
            if len(line) > 16384 or total > MAX_TRACE_BYTES:
                raise ValueError("Trace file/line limit exceeded")
            try:
                def reject_constant(_value):
                    raise ValueError("Non-finite trace number")
                row = json.loads(line, parse_constant=reject_constant)
            except (UnicodeError, RecursionError) as exc:
                raise ValueError("Malformed trace JSON") from exc
            if not isinstance(row, dict):
                raise ValueError("Invalid trace row")
            rows.append(row)
            if len(rows) > MAX_OPERATIONS + 2:
                raise ValueError("Too many trace rows")
    if len(rows) < 2:
        raise ValueError("Incomplete trace")
    metadata, end = rows[0], rows[-1]
    if metadata.get("kind") != "simavr_scenario_trace" or (type(metadata.get("schema_version")) is not int or metadata.get("schema_version") != 1) or metadata.get("profile") not in PROFILES:
        raise ValueError("Unsupported trace metadata")
    for key in ("runner_sha256", "firmware_sha256"):
        if not isinstance(metadata.get(key), str) or not re.fullmatch("[0-9a-f]{64}", metadata[key]):
            raise ValueError("Invalid trace artifact hash")
    if end.get("op") != "end" or end.get("status") not in ("passed", "failed", "cancelled"):
        raise ValueError("Trace has no complete terminal marker")
    operations = rows[1:-1]
    if integer(end["operations"], MAX_OPERATIONS) != len(operations):
        raise ValueError("Terminal operation count mismatch")
    for index, operation in enumerate(operations, 1):
        if operation.get("seq") != index or type(operation.get("seq")) is not int:
            raise ValueError("Trace sequence mismatch")
        validate_operation(operation)
    failed = end.get("failed_operation")
    if end["status"] == "failed":
        integer(failed, len(operations))
    elif failed is not None:
        raise ValueError("Unexpected failure marker")
    if end["status"] == "passed" and not any(op["op"] in ("expect", "metrics_expect", "memory_expect") for op in operations):
        raise ValueError("Passing trace contains no checks")
    return metadata, operations, end


def read_trace(path):
    try:
        return _read_trace(path)
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("Malformed scenario trace") from exc
