"""Instruction-level threshold sweeps and conservative UART-visible recovery brackets."""
import argparse
from pathlib import Path
import signal
import sys
from scenario_runs import StopFlag, run_scenario
from scenario_session import PROFILES


def exercise(session, profile, parameters):
    identity = PROFILES.index(profile)
    distance = profile in ("full", "distance")
    temperature = profile in ("full", "temperature")
    session.run(1.3)
    session.expect({"state": 1, "profile": identity}, "startup")
    points = []

    def snapshot():
        session.command(3)
        session.run(.7)
        return dict(session.last_telemetry)

    for enabled, command, healthy, enter, clear, field, low, high in (
            (distance, "echo", 2000, (1200, 1180, 1172, 1168, 1164, 1160, 1150, 1100),
             (1400, 1450, 1456, 1460, 1464, 1480, 1500), "dist", 19.8, 25.2),
            (temperature, "temp", 250, (340, 345, 349, 350, 351, 355, 360, 370),
             (350, 340, 335, 331, 330, 329, 325, 320), "temp", 33, 35.2)):
        session.input(command + " " + str(healthy))
        session.run(.8)
        for value in enter:
            # Reset to a healthy AUTO state before each entry probe; this is an
            # entry threshold sweep, not an accidental hysteresis history test.
            session.input(command + " " + str(healthy)); session.run(.8)
            session.input(command + " " + str(value)); session.run(.8)
            observed = snapshot()
            expected = 1
            if enabled:
                expected = 3 if (observed[field] < 19.9 if field == "dist" else observed[field] > 35.1) else 1
                ambiguous = 19.9 <= observed[field] <= 20.1 if field == "dist" else 34.9 <= observed[field] <= 35.1
                if ambiguous:
                    expected = observed["state"]
                    if expected not in (1, 3):
                        raise AssertionError("Ambiguous threshold produced a non-operating state")
            session.expect({"state": expected, "profile": identity}, "entry %s=%d" % (command, value))
            points.append({"phase": "entry", "input": command, "value": value, "observed": observed})
        # Each clear probe begins in an alarm if the input is enabled.
        alarm = 1000 if command == "echo" else 400
        for value in clear:
            session.input(command + " " + str(alarm)); session.run(.8)
            session.input(command + " " + str(value)); session.run(.8)
            observed = snapshot()
            expected = 1
            if enabled:
                expected = 1 if (observed[field] > 25.1 if field == "dist" else observed[field] < 32.9) else 3
                ambiguous = 24.9 <= observed[field] <= 25.1 if field == "dist" else 32.9 <= observed[field] <= 33.1
                if ambiguous:
                    expected = observed["state"]
                    if expected not in (1, 3):
                        raise AssertionError("Ambiguous clear threshold produced a non-operating state")
            session.expect({"state": expected, "profile": identity}, "clear %s=%d" % (command, value))
            points.append({"phase": "clear", "input": command, "value": value, "observed": observed})
        session.input(command + " " + str(healthy)); session.run(1)
        if enabled:
            for delay in (.05, .25, .45):
                session.input(command + " 0"); session.run(1)
                session.expect({"state": 4}, "required input loss")
                session.input(command + " " + str(healthy)); session.run(delay)
                session.command(255); session.run(.9)
                session.expect({"state": 4}, "reset before 500 ms from restore")
                session.command(255); session.run(.8)
                session.expect({"state": 1}, "reset after healthy acquisition and recovery interval")
    session.notes["points"] = points
    session.notes["timing_scope"] = "Conservative UART-visible brackets; ADC acquisition and rounded telemetry prevent exact internal deadline measurement."
    session.perform({"op": "memory_expect", "expected": {"minimum_gap_bytes_min": 512}, "label": "observed stack margin"})
    session.metrics()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runner", type=Path, required=True)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--profile", choices=PROFILES, default="full")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    stop = StopFlag(1800)
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: stop.set())
    result = run_scenario("simavr_boundary_sweep", args.runner, args.elf, args.profile,
                          {"revision": 1}, args.report, stop, exercise)
    print(result["status"], result["reason"], args.report)
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
