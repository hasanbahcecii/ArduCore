"""Profile-specific, seeded instruction/peripheral/UART stress."""
import random

from scenario_session import PROFILES


def exercise(session, profile, parameters):
    identity = PROFILES.index(profile)
    distance, temperature = profile in ("full", "distance"), profile in ("full", "temperature")
    rng = random.Random(parameters["seed"])

    def state(expected, label):
        # Drain old UART snapshots; do not confuse a queued line with a current mode.
        for _ in range(16):
            if session.last_telemetry and session.last_telemetry["state"] == expected:
                break
            session.run(.1)
        values = {"profile": identity, "state": expected, "alarm": expected in (3, 4)}
        if not distance:
            values["dist"] = -1
        if not temperature:
            values["temp"] = -1
        session.expect(values, label)

    session.run(1.3)
    state(1, "boot AUTO / profile identity")
    initial = session.metrics()
    session.notes["completed_simulated_minutes"] = 0
    for minute in range(parameters["minutes"]):
        cycle_start = session.metrics()["cycles"]
        session.input("echo 1000"); session.run(.7); state(3 if distance else 1, "distance alarm or disabled input")
        session.input("echo 2000"); session.run(.7); state(1, "distance clear")
        session.input("temp 400"); session.run(.7); state(3 if temperature else 1, "temperature alarm or disabled input")
        session.input("temp 250"); session.run(.7); state(1, "temperature clear")
        for enabled, command, restore in ((distance, "echo 0", "echo 2000"), (temperature, "temp 0", "temp 250")):
            session.input(command); session.run(.9)
            fault = 4 if enabled else 1
            state(fault, "required/disabled sensor loss")
            session.command(255); session.run(.6); state(fault, "reset while input invalid")
            session.input(restore); session.run(1); state(fault, "restored input without reset")
            session.command(255); session.run(.7); state(1, "explicit recovery")
        # Seed-dependent healthy operating points and malformed serial traffic.
        session.input("echo " + str(rng.randint(1500, 3500)))
        session.input("temp " + str(rng.randint(200, 320)))
        session.run(.7); state(1, "seeded healthy inputs")
        noise = bytes(rng.choice([byte for byte in range(256) if byte != 2]) for _ in range(64))
        session.input("rx " + noise.hex())
        session.input("rx 0201030209")
        session.run(.6); state(1, "malformed traffic cannot select a mode")
        previous = 1
        for _ in range(12):
            mode = rng.choice([value for value in (0, 1, 2, 3) if value != previous])
            session.command(1, mode)
            session.command(3)
            session.run(.18); state(mode, "seeded mode transition")
            previous = mode
        session.command(1, 1); session.run(.6); state(1, "return to AUTO")
        session.input("rx " + ("0203000303" * 40))
        session.run(.7); state(1, "TX backpressure")
        session.expect({"rx_errors": minute}, "no unexpected paced UART loss")
        session.input("fe 255")
        session.command(3); session.run(.7)
        session.expect({"rx_errors": minute+1, "tx_dropped_min": 1}, "injected FE and exercised TX drops")
        elapsed = (session.metrics()["cycles"] - cycle_start) / 16000000
        if elapsed > 60:
            raise AssertionError("Scenario minute exceeded its simulated-time budget")
        session.run(60-elapsed); state(1, "sustained periodic telemetry")
        session.perform({"op": "metrics_expect", "expected": {"boots": initial["boots"]},
                         "label": "no unexpected watchdog/reset"})
        session.perform({"op": "memory_expect", "expected": {"minimum_gap_bytes_min": 512},
                         "label": "observed SRAM headroom budget"})
        session.notes["completed_simulated_minutes"] = minute+1
        print("%s seed=%d simulated minute %d/%d" % (profile, parameters["seed"], minute+1, parameters["minutes"]), flush=True)
    session.metrics()
