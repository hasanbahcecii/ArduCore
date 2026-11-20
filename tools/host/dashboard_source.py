"""Single-owner, bounded simulator transport for the desktop panel; no serial."""
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import queue
import threading
import time

import arducore_host as host
from virtual_scenarios import scenario

ROOT = Path(__file__).resolve().parents[2]


class VirtualDevice:
    def __init__(self, runner, elf):
        self.runner, self.elf = Path(runner), Path(elf)
        self.events = queue.Queue(maxsize=128)
        self.commands = queue.Queue(maxsize=16)
        self.stop_event = threading.Event()
        self.thread = None
        self.dropped = 0
        self.profile = None

    def start(self):
        if self.thread is not None:
            raise RuntimeError("Virtual device already started")
        if not self.runner.is_file() or not self.elf.is_file():
            raise ValueError("Simulator runner and ELF must exist")
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def publish(self, kind, data):
        try:
            self.events.put_nowait((kind, data))
        except queue.Full:
            self.dropped += 1

    def send(self, command, data=0):
        host.frame(command, data)
        if self.thread is None or not self.thread.is_alive() or self.stop_event.is_set():
            raise RuntimeError("Virtual device is not running")
        try:
            self.commands.put_nowait((command, data))
        except queue.Full as exc:
            raise RuntimeError("Virtual command queue is full") from exc

    def apply_scenario(self, name):
        scenario(name, self.profile)
        if self.thread is None or not self.thread.is_alive() or self.stop_event.is_set():
            raise RuntimeError("Virtual device is not running")
        try:
            self.commands.put_nowait(("scenario", name))
        except queue.Full as exc:
            raise RuntimeError("Virtual command queue is full") from exc

    def run(self):
        spec = importlib.util.spec_from_file_location("panel_virtual_bridge", ROOT / "tests/simulation/bridge.py")
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
            decoder = module.host.LineDecoder()
            def deliver(wire):
                for kind, data in decoder.feed(wire):
                    if kind == "telemetry":
                        self.profile = data.get("profile")
                    self.publish(kind, data)
            with module.Device(self.runner, self.elf, cancel=self.stop_event) as device:
                self.publish("connected", {"source": "simavr", "elf": self.elf.name})
                while not self.stop_event.is_set():
                    started = time.monotonic()
                    try:
                        command, data = self.commands.get_nowait()
                        if command == "scenario":
                            value = scenario(data, self.profile)
                            deliver(device.exchange("echo " + str(value.echo_us))[0])
                            deliver(device.exchange("temp " + str(value.temperature_mv))[0])
                            self.publish("scenario", {"name": data, "echo_us": value.echo_us,
                                                       "temperature_mv": value.temperature_mv,
                                                       "source": "simavr", "reset_sent": False})
                        else:
                            deliver(device.command(command, data))
                            self.publish("sent", {"command": command, "data": data, "acknowledged": False})
                    except queue.Empty:
                        pass
                    deliver(device.run(0.1))
                    device.records.clear()
                    device.raw.clear()
                    self.stop_event.wait(max(0.0, 0.1 - (time.monotonic() - started)))
        except Exception as exc:
            if not self.stop_event.is_set():
                self.publish("error", str(exc))
        finally:
            self.publish("disconnected", {})

    def poll(self):
        output = []
        for _ in range(128):
            try:
                output.append(self.events.get_nowait())
            except queue.Empty:
                break
        return output

    def stop(self):
        self.stop_event.set()

    def join(self, timeout=3):
        if self.thread:
            self.thread.join(timeout)
        return self.thread is None or not self.thread.is_alive()


class EventRecorder:
    """Keep the existing host JSONL format; never overwrite a previous capture."""
    def __init__(self, path, source):
        self.output = Path(path).open("x", encoding="utf-8")
        self.bytes_written = 0
        try:
            self.write("metadata", {"source": source, "synthetic": source == "demo",
                                    "hardware_verified": False})
        except BaseException:
            self.output.close()
            raise

    def write(self, kind, data):
        line = json.dumps({"time": datetime.now(timezone.utc).isoformat(),
                           "type": kind, "data": data}, allow_nan=False) + "\n"
        if self.bytes_written + len(line.encode("utf-8")) > 64 * 1024 * 1024:
            raise ValueError("Capture reached the 64 MiB recording limit")
        self.output.write(line)
        self.output.flush()
        self.bytes_written += len(line.encode("utf-8"))

    def close(self):
        self.output.close()
