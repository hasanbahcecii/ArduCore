"""Sequential, display-free acceptance batches using the same engine as Tk."""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
import os
import resource
from pathlib import Path
import shutil
import signal
import sys
import time
import uuid

from acceptance_plan import PROFILES
from automatic_test import AutomaticTest, DEFAULT_OUTPUT
from dashboard_source import VirtualDevice

ROOT = Path(__file__).resolve().parents[2]


class StopRequest:
    # A signal handler only assigns a flag: no locks or file I/O in handlers.
    def __init__(self):
        self.requested = False

    def set(self):
        self.requested = True

    def is_set(self):
        return self.requested

    def wait(self, seconds):
        if not self.requested:
            time.sleep(seconds)


def write_json(path, data):
    pending = path.with_suffix(".json.tmp")
    pending.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    pending.replace(path)


class ResourceGuard:
    def __init__(self, directory, memory_mib=0, free_mib=0, budget_mib=512):
        self.directory = Path(directory)
        self.memory = memory_mib * 1048576
        self.free = free_mib * 1048576
        self.budget = budget_mib * 1048576
        self.last = -float("inf")
        self.reason = None

    def check(self, force=False):
        if not force and time.monotonic() - self.last < .25:
            return self.reason
        self.last = time.monotonic()
        if self.memory:
            try:
                available = next(int(line.split()[1])*1024 for line in
                                 Path("/proc/meminfo").read_text().splitlines()
                                 if line.startswith("MemAvailable:"))
            except (OSError, StopIteration) as exc:
                raise RuntimeError("Requested memory guard is unavailable") from exc
            if available < self.memory:
                self.reason = "Available memory below requested floor"
        if shutil.disk_usage(self.directory).free < self.free:
            self.reason = "Free disk below requested floor"
        used = 0
        for path in self.directory.rglob("*"):
            if path.is_file() and not path.is_symlink():
                used += path.stat().st_size
        if used > self.budget:
            self.reason = "Batch disk budget exceeded"
        return self.reason


def cached_artifacts(cache, profile):
    spec = importlib.util.spec_from_file_location("acceptance_studio_cache", ROOT / "tools/studio.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.cached(cache, profile)


def host_observations():
    result = {"python_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024 if sys.platform == "linux" else None}
    try:
        result["open_fds_after"] = len(os.listdir("/proc/self/fd"))
    except OSError:
        result["open_fds_after"] = None
    return result


def run_one(runner, elf, profile, directory, stop, timeout, guard):
    source = VirtualDevice(runner, elf)
    run = None
    started = time.monotonic()
    try:
        source.start()
        run = AutomaticTest(source, directory, profile=profile)
        while run.active:
            reason = guard.check()
            if stop.is_set() or reason:
                run.cancel(reason or "Batch interrupted by signal")
                break
            if time.monotonic() - started > timeout:
                run.finish("failed", "Per-run wall time limit exceeded")
                break
            for kind, data in source.poll():
                run.feed(kind, data)
            run.tick()
            if source.thread and not source.thread.is_alive() and run.active:
                run.finish("failed", "Virtual source stopped without a complete result")
            if run.active:
                stop.wait(.02)
    finally:
        if run and run.active:
            run.cancel("Batch exited before completion")
        source.stop()
        if not source.join(3):
            if run:
                run.status, run.reason = "failed", "Virtual source did not stop"
                run.save()
            raise RuntimeError("Virtual source did not stop")
    return run


def bounded_int(low, high):
    def parse(value):
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError("Expected %d..%d" % (low, high))
        return number
    return parse


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selected = parser.add_mutually_exclusive_group()
    selected.add_argument("--profile", choices=PROFILES)
    selected.add_argument("--all-profiles", action="store_true")
    parser.add_argument("--runner", type=Path)
    images = parser.add_mutually_exclusive_group()
    images.add_argument("--elf", type=Path)
    images.add_argument("--elf-dir", type=Path)
    parser.add_argument("--cache", type=Path, help="Prepared studio cache; no downloads/builds")
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--repeat", type=bounded_int(1, 20), default=1)
    parser.add_argument("--timeout", type=bounded_int(5, 180), default=90)
    parser.add_argument("--min-available-mib", type=bounded_int(0, 1048576), default=0)
    parser.add_argument("--min-free-mib", type=bounded_int(0, 1048576), default=0)
    parser.add_argument("--disk-budget-mib", type=bounded_int(1, 1024), default=512)
    args = parser.parse_args(argv)
    args.report_dir = args.report_dir.expanduser()
    if bool(args.runner) != bool(args.elf or args.elf_dir):
        parser.error("--runner requires --elf or --elf-dir, and vice versa")
    if args.all_profiles and args.elf:
        parser.error("--all-profiles requires a directory of ELF images")
    if args.cache and args.runner:
        parser.error("Choose a prepared cache or explicit simulator files")
    profiles = PROFILES if args.all_profiles else (args.profile or "full",)
    cache = (args.cache or Path(os.environ.get("XDG_CACHE_HOME", str(Path.home()/".cache"))) / "arducore/studio").expanduser()
    stop = StopRequest()
    previous = {}
    directory = None
    summary = None
    try:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        directory = args.report_dir / ("arducore-batch-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        directory.mkdir()
        summary = {"kind": "virtual_acceptance_batch", "schema_version": 1,
                   "source": "simavr", "hardware_verified": False, "status": "running",
                   "profiles": list(profiles), "repeat": args.repeat,
                   "started_utc": datetime.now(timezone.utc).isoformat(), "runs": [], "not_run": [],
                   "host_baseline": host_observations()}
        write_json(directory / "batch.json", summary)
        guard = ResourceGuard(directory, args.min_available_mib, args.min_free_mib, args.disk_budget_mib)
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, lambda *_: stop.set())
        tasks = [(iteration, profile) for iteration in range(1, args.repeat+1) for profile in profiles]
        for position, (iteration, profile) in enumerate(tasks):
            reason = guard.check()
            if stop.is_set() or reason:
                summary["reason"] = reason or "Batch interrupted by signal"
                summary["not_run"] = [{"iteration": i, "profile": p, "reason": summary["reason"]}
                                      for i, p in tasks[position:]]
                break
            entry = {"iteration": iteration, "profile": profile}
            try:
                if args.runner:
                    runner = args.runner
                    elf = args.elf or args.elf_dir / profile / "arducore.ino.elf"
                else:
                    runner, elf = cached_artifacts(cache, profile)
                run = run_one(runner, elf, profile, directory, stop, args.timeout, guard)
                entry.update(status=run.status, reason=run.reason,
                             report=str((run.directory / "report.json").relative_to(directory)),
                             passed_steps=sum(item["status"] == "passed" for item in run.results),
                             applicable_steps=len(run.results), skipped_groups=len(run.skipped))
            except (OSError, ValueError, RuntimeError) as exc:
                entry.update(status="failed", reason=str(exc), report=None)
            entry["host_observations"] = host_observations()
            summary["runs"].append(entry)
            print("%d %s: %s" % (iteration, profile, entry["status"]), flush=True)
            write_json(directory / "batch.json", summary)
            reason = guard.check(force=True)
            if reason:
                summary["reason"] = reason
                summary["not_run"] = [{"iteration": i, "profile": p, "reason": reason}
                                      for i, p in tasks[position+1:]]
                break
        complete = len(summary["runs"]) == len(tasks) and not summary["not_run"]
        statuses = [entry["status"] for entry in summary["runs"]]
        summary["status"] = ("cancelled" if stop.is_set() or summary.get("reason") or summary["not_run"] or "cancelled" in statuses else
                             "passed" if complete and all(s == "passed" for s in statuses) else "failed")
        summary["finished_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(directory / "batch.json", summary)
        print("Report:", directory / "batch.json", flush=True)
        return 0 if summary["status"] == "passed" else 130 if summary["status"] == "cancelled" else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print("Acceptance batch:", exc, file=sys.stderr)
        if directory and summary:
            summary.update(status="failed", reason=str(exc))
            try:
                write_json(directory / "batch.json", summary)
            except OSError:
                pass
        return 1
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


if __name__ == "__main__":
    raise SystemExit(main())
