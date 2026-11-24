#!/usr/bin/env python3
"""One entry point for offline demo, recordings and explicitly prepared simavr."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ("full", "uart", "distance", "temperature", "buzzer", "servo")
ENV = {"CUDA_VISIBLE_DEVICES": "-1", "NVIDIA_VISIBLE_DEVICES": "void",
       "LIBGL_ALWAYS_SOFTWARE": "1", "ARDUCORE_BUILD_JOBS": "1"}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(profile):
    files = sorted((ROOT / "firmware").rglob("*"))
    files += [ROOT / p for p in ("tests/simulation/runner.c", "tools/build_firmware.sh",
                                 "tools/simulation/setup_simavr.sh", "tools/simulation/build_runner.sh")]
    digest = hashlib.sha256(profile.encode())
    for path in files:
        if path.is_file():
            digest.update(str(path.relative_to(ROOT)).encode())
            digest.update(bytes.fromhex(sha(path)))
    return digest.hexdigest()


def paths(cache, profile):
    return cache / "runner", cache / "profiles" / profile / "arducore.ino.elf", cache / (profile + ".json")


def cached(cache, profile):
    runner, elf, manifest = paths(cache, profile)
    if not manifest.is_file() or manifest.stat().st_size > 32768:
        raise ValueError("Virtual profile not prepared; run --virtual --prepare --profile " + profile)
    data = json.loads(manifest.read_text())
    if (not isinstance(data, dict) or data.get("fingerprint") != fingerprint(profile) or
        not runner.is_file() or not os.access(runner, os.X_OK) or not elf.is_file() or
        data.get("runner_sha256") != sha(runner) or data.get("elf_sha256") != sha(elf)):
        raise ValueError("Virtual artifacts changed or sources are newer; rerun --prepare")
    return runner, elf


def prepare(cache, profile, config=None):
    """Explicit network/build operation. Never installs packages or uploads."""
    cli = shutil.which("arduino-cli")
    if not cli:
        raise ValueError("Install Arduino CLI 1.5.1, then arduino:avr@1.8.6; see docs/telemetry-studio.md")
    version = subprocess.check_output([cli, "version"], text=True)
    if "Version: 1.5.1 " not in version and not version.strip().endswith("Version: 1.5.1"):
        raise ValueError("Preparation requires Arduino CLI 1.5.1")
    prefix = [cli] + (["--config-file", str(config)] if config else [])
    cores = json.loads(subprocess.check_output(prefix + ["core", "list", "--format", "json"], text=True))
    if not any(p.get("id") == "arduino:avr" and p.get("installed_version") == "1.8.6"
               for p in cores.get("platforms", [])):
        raise ValueError("Install the pinned core: arduino-cli core install arduino:avr@1.8.6")
    for tool in ("git", "make", "cc", "pkg-config"):
        if not shutil.which(tool):
            raise ValueError("Missing build prerequisite: " + tool)
    if subprocess.run(["pkg-config", "--exists", "libelf"]).returncode:
        raise ValueError("Install libelf-dev before --prepare")
    cache.mkdir(parents=True, exist_ok=True)
    runner, elf, manifest = paths(cache, profile)
    manifest.unlink(missing_ok=True)  # Failed/interrupted builds are never current.
    env = dict(os.environ, **ENV, ARDUCORE_SERVO_MIN_US="1000", ARDUCORE_SERVO_MAX_US="2000")
    subprocess.run([str(ROOT / "tools/simulation/setup_simavr.sh"), str(cache / "simavr")],
                   check=True, env=env)
    subprocess.run([str(ROOT / "tools/simulation/build_runner.sh"), str(cache / "simavr"), str(runner)],
                   check=True, env=env)
    args = [str(ROOT / "tools/build_firmware.sh"), profile, "--build-path", str(elf.parent),
            "--jobs", "1"]
    if config:
        args += ["--config-file", str(config)]
    subprocess.run(args, check=True, env=env)
    data = {"fingerprint": fingerprint(profile), "runner_sha256": sha(runner),
            "elf_sha256": sha(elf), "core": "1.8.6", "cli": "1.5.1", "profile": profile}
    manifest.write_text(json.dumps(data, indent=2) + "\n")
    return runner, elf


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--file", type=Path)
    mode.add_argument("--report", type=Path, help="Open recorded automatic acceptance evidence")
    mode.add_argument("--virtual", action="store_true")
    parser.add_argument("--profile", choices=PROFILES, default="full")
    parser.add_argument("--prepare", action="store_true", help="Explicitly fetch/build the pinned simulator and profile")
    parser.add_argument("--no-launch", action="store_true", help="Prepare/check only; do not open a display")
    parser.add_argument("--check", action="store_true", help="Check dependencies/artifacts without running the GUI")
    parser.add_argument("--cache", type=Path, default=Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "arducore/studio")
    parser.add_argument("--cli-config", type=Path)
    args = parser.parse_args(argv)
    if args.prepare and not args.virtual:
        parser.error("--prepare requires --virtual")
    if args.check and args.prepare:
        parser.error("Choose --check or --prepare")
    try:
        if importlib.util.find_spec("tkinter") is None and not (args.no_launch and args.prepare):
            raise ValueError("Install python3-tk and use /usr/bin/python3")
        command = [sys.executable, str(ROOT / "tools/host/dashboard.py")]
        if args.virtual:
            cache = args.cache.expanduser().resolve()
            runner, elf = prepare(cache, args.profile, args.cli_config) if args.prepare else cached(cache, args.profile)
            command += ["--runner", str(runner), "--elf", str(elf)]
        elif args.report:
            if not args.report.is_file():
                raise ValueError("Report must exist and be a regular file")
            command += ["--report", str(args.report.resolve())]
        elif args.file:
            if not args.file.is_file():
                raise ValueError("Recording must exist and be a regular file")
            command += ["--file", str(args.file.resolve())]
        else:
            command += ["--demo"]
        if args.check or args.no_launch:
            print("Ready:", " ".join(command))
            return 0
        return subprocess.run(command, env=dict(os.environ, **ENV)).returncode
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print("Studio:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
