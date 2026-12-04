"""Single and matrix stress/replay CLI; no physical transports or graphics."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import os
import signal
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/host"))
from acceptance_cli import cached_artifacts, bounded_int
from scenario_session import PROFILES, read_trace
from scenario_runs import StopFlag, run_scenario, replay, save
from profile_stress import exercise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--profile", choices=PROFILES)
    selection.add_argument("--all-profiles", action="store_true")
    parser.add_argument("--runner", type=Path)
    images = parser.add_mutually_exclusive_group()
    images.add_argument("--elf", type=Path)
    images.add_argument("--elf-dir", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--minutes", type=bounded_int(1, 1440), default=60, help="Simulated minutes per case")
    seeds = parser.add_mutually_exclusive_group()
    seeds.add_argument("--seed", type=bounded_int(0, 2**32-1))
    seeds.add_argument("--seeds", nargs="+", type=bounded_int(0, 2**32-1))
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--report", type=Path, help="Single-case JSON; refuses existing paths")
    output.add_argument("--report-dir", type=Path)
    parser.add_argument("--wall-seconds", type=bounded_int(5, 28800), default=3600)
    parser.add_argument("--replay", type=Path, help="Validated virtual-operation trace")
    parser.add_argument("--allow-artifact-change", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.runner) != bool(args.elf or args.elf_dir):
        parser.error("--runner requires --elf or --elf-dir, and vice versa")
    if args.all_profiles and args.elf:
        parser.error("All profiles require an ELF directory")
    if args.runner and args.cache:
        parser.error("Choose explicit artifacts or a prepared cache")
    if args.allow_artifact_change and not args.replay:
        parser.error("--allow-artifact-change requires --replay")
    seeds = args.seeds or [42517 if args.seed is None else args.seed]
    if len(seeds) > 16 or len(set(seeds)) != len(seeds):
        parser.error("Use 1..16 distinct seeds")
    if args.replay and (args.all_profiles or args.seeds is not None or args.seed is not None):
        parser.error("Replay selects the trace profile and operation sequence")
    profiles = PROFILES if args.all_profiles else (args.profile or "full",)
    if args.replay:
        try:
            metadata, _, _ = read_trace(args.replay)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.error(str(exc))
        if args.profile and args.profile != metadata["profile"]:
            parser.error("Selected profile contradicts trace")
        profiles, seeds = (metadata["profile"],), [None]
    if args.report and len(profiles)*len(seeds) != 1:
        parser.error("--report is single-case; use --report-dir for matrices")
    cache = (args.cache or Path(os.environ.get("XDG_CACHE_HOME", str(Path.home()/".cache"))) / "arducore/studio").expanduser()
    stop = StopFlag(args.wall_seconds)
    previous = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.signal(signum, lambda *_: stop.set())
    summary = None
    try:
        if args.report:
            parent = args.report.expanduser().parent
            summary_path = None
        else:
            root = (args.report_dir or Path.home()/".local/state/arducore/stress").expanduser()
            parent = root / ("stress-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
            parent.mkdir(parents=True)
            summary_path = parent / "matrix.json"
        tasks = [(profile, seed) for profile in profiles for seed in seeds]
        summary = {"kind": "simavr_stress_matrix", "schema_version": 1, "source": "simavr",
                   "status": "running", "profiles": list(profiles), "seeds": seeds,
                   "minutes_per_case": args.minutes, "runs": [], "not_run": [],
                   "hardware_accessed": False, "gpu_used": False}
        if summary_path:
            save(summary_path, summary)
        for index, (profile, seed) in enumerate(tasks):
            if stop.is_set():
                summary["not_run"] = [{"profile": p, "seed": s, "reason": stop.reason()} for p, s in tasks[index:]]
                break
            report = args.report.expanduser() if args.report else parent / ("%s-%s" % (profile, seed)) / "report.json"
            entry = {"profile": profile, "seed": seed, "report": str(report.relative_to(parent))}
            try:
                if args.runner:
                    runner = args.runner
                    elf = args.elf or args.elf_dir / profile / "arducore.ino.elf"
                else:
                    runner, elf = cached_artifacts(cache, profile)
                if args.replay:
                    result = replay(runner, elf, args.replay, report, stop, args.allow_artifact_change)
                else:
                    result = run_scenario("simavr_instruction_soak", runner, elf, profile,
                                          {"minutes": args.minutes, "seed": seed}, report, stop, exercise)
                entry.update(status=result["status"], assertions=result.get("assertions", 0), reason=result.get("reason", ""))
            except (OSError, ValueError, RuntimeError) as exc:
                entry.update(status="failed", reason=str(exc))
            summary["runs"].append(entry)
            print("%s seed=%s: %s; report=%s" % (profile, seed, entry["status"], report), flush=True)
            if summary_path:
                save(summary_path, summary)
        statuses = [row["status"] for row in summary["runs"]]
        summary["status"] = ("cancelled" if stop.is_set() or summary["not_run"] or "cancelled" in statuses else
                             "passed" if len(statuses) == len(tasks) and all(status == "passed" for status in statuses) else "failed")
        if summary_path:
            save(summary_path, summary)
            print("Matrix:", summary_path, flush=True)
        return 0 if summary["status"] == "passed" else 130 if summary["status"] == "cancelled" else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print("Stress:", exc, file=sys.stderr)
        return 1
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


if __name__ == "__main__":
    raise SystemExit(main())
