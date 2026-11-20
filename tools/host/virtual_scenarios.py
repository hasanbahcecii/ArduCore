"""Explicit simulator input presets. They never send a firmware mode/reset."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    label: str
    echo_us: int
    temperature_mv: int
    profiles: tuple


SENSOR_PROFILES = (0, 2, 3)
SCENARIOS = {
    "normal": Scenario("Normal girdiler", 2000, 250, SENSOR_PROFILES),
    "near": Scenario("Yakin engel (~14 cm)", 800, 250, (0, 2)),
    "hot": Scenario("Yuksek sicaklik (~45 C)", 2000, 450, (0, 3)),
    "distance_loss": Scenario("Mesafe sensoru kaybi", 0, 250, (0, 2)),
    "temperature_loss": Scenario("Sicaklik gecersiz (0 V)", 2000, 0, (0, 3)),
}


def available(profile):
    return {name: value for name, value in SCENARIOS.items() if profile in value.profiles}


def scenario(name, profile):
    if not isinstance(name, str) or name not in SCENARIOS:
        raise ValueError("Unknown virtual scenario")
    value = SCENARIOS[name]
    if profile not in value.profiles:
        raise ValueError("This scenario requires an active sensor in the selected firmware profile")
    return value
