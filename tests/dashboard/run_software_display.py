#!/usr/bin/env python3
"""Always create an isolated software X display; never use the desktop display."""
import argparse
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xvfb", default=shutil.which("Xvfb"))
    parser.add_argument("--report", type=Path, help="Also run the 50000-record GUI benchmark")
    parser.add_argument("--runner", type=Path)
    parser.add_argument("--elf", type=Path)
    args = parser.parse_args()
    if not args.xvfb:
        parser.error("Install Xvfb or provide --xvfb; no physical display fallback")
    if bool(args.runner) != bool(args.elf):
        parser.error("--runner and --elf must be provided together")
    environment = os.environ.copy()
    environment.update({"LIBGL_ALWAYS_SOFTWARE": "1", "CUDA_VISIBLE_DEVICES": "-1",
                        "NVIDIA_VISIBLE_DEVICES": "void", "QT_QUICK_BACKEND": "software"})
    if args.runner:
        environment["ARDUCORE_SIM_RUNNER"] = str(args.runner.resolve())
        environment["ARDUCORE_SIM_ELF"] = str(args.elf.resolve())
    with tempfile.TemporaryDirectory() as directory:
        read_fd, write_fd = os.pipe()
        process = None
        try:
            with (Path(directory) / "xvfb.log").open("wb") as output:
                process = subprocess.Popen([str(args.xvfb), "-displayfd", str(write_fd),
                                            "-screen", "0", "1280x960x24", "-nolisten", "tcp",
                                            "-noreset", "-extension", "GLX", "-extension", "DRI3"],
                                           pass_fds=(write_fd,), stdout=output, stderr=output, env=environment)
            os.close(write_fd)
            write_fd = None
            if not select.select([read_fd], [], [], 10)[0]:
                raise RuntimeError("Xvfb did not report a display")
            number = os.read(read_fd, 64).decode().strip()
            if not number.isdigit():
                raise RuntimeError("Invalid virtual display response")
            environment["DISPLAY"] = ":" + number
            environment["ARDUCORE_SOFTWARE_DISPLAY"] = "1"
            tests = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests/dashboard", "-v"],
                                   cwd=ROOT, env=environment, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, timeout=120)
            print(tests.stdout, end="")
            if tests.returncode or 'invalid command name' in tests.stdout:
                raise RuntimeError("Dashboard tests or callback cleanup failed")
            if args.report:
                subprocess.run([sys.executable, str(ROOT / "tests/dashboard/performance.py"),
                                "--report", str(args.report.resolve())], cwd=ROOT, env=environment,
                               check=True, timeout=120)
        finally:
            os.close(read_fd)
            if write_fd is not None:
                os.close(write_fd)
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


if __name__ == "__main__":
    main()
