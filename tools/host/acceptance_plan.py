"""Shared profile-aware software acceptance definitions; never physical proof."""
PROFILES = ("full", "uart", "distance", "temperature", "buzzer", "servo")
COMMANDS = {"reset": (255, 0), "auto": (1, 1), "idle": (1, 0),
            "mode_alarm": (1, 3), "status": (3, 0)}


def plan(profile):
    if profile not in PROFILES:
        raise ValueError("Unknown acceptance profile")
    identity = PROFILES.index(profile)
    distance = profile in ("full", "distance")
    temperature = profile in ("full", "temperature")
    healthy = {"profile": identity}
    healthy.update({"dist_min": 25} if distance else {"dist": -1})
    healthy.update({"temp_min": 1, "temp_max": 33} if temperature else {"temp": -1})
    steps, skipped = [], []

    def add(label, action, state, override=None, hold=.3):
        expected = dict(healthy, state=state)
        if override:
            for key in override:
                base = key.removesuffix("_min").removesuffix("_max")
                for old in (base, base + "_min", base + "_max"):
                    expected.pop(old, None)
            expected.update(override)
        steps.append((label, action, expected, hold))

    add("Normal", "normal" if distance or temperature else "auto", 1, hold=.5)
    if distance:
        add("Yakin engel", "near", 3, {"dist_min": 0, "dist_max": 19.9})
        add("Normal / alarm temizleme", "normal", 1)
    else:
        skipped.append({"name": "distance_alarm", "status": "skipped", "reason": "Distance sensor disabled in this profile"})
    if temperature:
        add("Yuksek sicaklik", "hot", 3, {"temp_min": 35.1})
        add("Normal / soguma", "normal", 1)
    else:
        skipped.append({"name": "temperature_alarm", "status": "skipped", "reason": "Temperature sensor disabled in this profile"})
    for enabled, group, label, action, field in (
        (distance, "distance_fault_recovery", "Mesafe kaybi", "distance_loss", "dist"),
        (temperature, "temperature_fault_recovery", "Sicaklik gecersiz", "temperature_loss", "temp"),
    ):
        if enabled:
            add(label, action, 4, {field: -1})
            add("Geri gelme / FAULT kilidi", "normal", 4, hold=.8)
            add("Acik RESET / AUTO", "reset", 1)
        else:
            skipped.append({"name": group, "status": "skipped", "reason": field + " input disabled in this profile"})
    if not (distance or temperature):
        add("Durum sorgusu", "status", 1)
        add("Acik ALARM", "mode_alarm", 3)
        add("IDLE", "idle", 0)
        add("AUTO", "auto", 1)
        add("Acik RESET / AUTO", "reset", 1)
    return tuple(steps), skipped


# Backwards-compatible full-profile definition, including its eleven checks.
STEPS = plan("full")[0]
