# Telemetry Studio

Local Tk panel for recordings and the existing AVR simulator. It never opens a
physical serial port. Firmware/protocol remain v0.8.

## Ubuntu setup

```sh
sudo apt-get install python3-tk
/usr/bin/python3 tools/studio.py --demo
/usr/bin/python3 tools/studio.py --file session.jsonl
```

A desktop display is required. No GPU framework or new pip dependency is needed.
The default demo is marked synthetic: it illustrates data and is not a complete
firmware state-machine simulation.

## Analysis

Open host JSONL logs, panel exports/captures or raw telemetry lines. Recorded
commands are never executed. Filter by profile/state/alarm, seek with the graph
or timeline, and replay at 0.25x to 8x. Space toggles playback.

Summaries cover the filtered session. Cards show the last matching sample before
the cursor, which can be older than the cursor. Graphs retain actual times and
break at invalid/filtered samples or gaps over two seconds. Unavailable (-1)
readings are excluded from statistics. Plots retain bucket extrema with at most
1000 points per sensor. Threshold lines are nominal, not calibration results.

CSV/JSONL exports cover the whole filter and refuse to overwrite files. JSONL
can be reopened. Synthetic/source and timing-quality metadata survive export.

## Virtual source

Build the runner and ELF following [simulation.md](simulation.md), then select
both through Sanal Cihaz or supply --runner and --elf to dashboard.py.
Only execute a trusted locally built runner. Transport is pipes. Virtual
STATUS/IDLE/AUTO/ALARM/RESET controls appear only while connected; a sent command
is not an acknowledgement. After the first telemetry sample, the panel enables
sensor scenarios supported by that profile. Full offers normal inputs, near
obstacle (~14 cm), hot (~45 C), missing distance echo and invalid temperature
(0 V). Distance/temperature profiles expose only relevant choices. UART/buzzer/
servo have no active sensors, so the selector stays disabled.

Uygula queues both virtual inputs and records a scenario event if capture is
active. Watch later telemetry for the outcome; applying inputs is not a firmware
acknowledgement. These presets do not change mode or send RESET. After a sensor
fault, choose normal inputs, wait for continuously healthy readings, and send
RESET explicitly to release the firmware's latched FAULT. Restoring values
alone must leave FAULT active. No recorded scenario is executed on replay.

Sanal Akisi Kaydet captures events. Sanali Durdur stops capture/source, leaving
recent history for replay. Closing stops the simulator child, including when
it is stalled before READY or while answering a command. Cancellation interrupts
the pending operation and kills/reaps an unresponsive child. A user-requested
stop is not displayed as a simulator error.

## Bounds

Regular input files: 64 MiB, 16384 bytes per line, 50000 telemetry records.
Malformed lines are counted/skipped. File/record-limit failures preserve the
previous session. Raw untimestamped data uses marked estimated 0.5-second
spacing. Backward clock jumps are rebased and counted.

Live history retains 3600 readings. Captures stop at 64 MiB; captures over
50000 readings must be split before reopening. Queues hold 128 events and 16
commands. Drops are reported/exported; capture shares the display queue and
is not lossless if the GUI stalls. Recording stops on write failure.

## Software checks

Install python3-tk and xvfb. Run:

```sh
/usr/bin/python3 tests/dashboard/run_software_display.py \
  --runner /path/to/runner --elf /path/to/firmware.elf \
  --report /tmp/dashboard-performance.json
```

The launcher creates isolated Xvfb with GLX/DRI3 disabled, never the desktop
display. Without simulator paths (arguments or environment), integration skips.
CI supplies paths and checks actual ELF streaming, commands, capture and close.
The 50000-record benchmark checks bounded canvas items and Python RSS below
384 MiB; total Xvfb/simulator limits must be applied externally.
Physical/electrical validation remains deferred.

Local [performance evidence](evidence/telemetry-studio-performance.json) records
50000 samples loaded in 0.65 s and 20 redraw cycles in 2.99 s on one CPU.
Measured combined job peak was about 102 MiB, below the 1.5 GiB imposed limit.
These are observations on that machine, not universal performance guarantees.

Cancellation regression tests use deliberately stalled local child processes,
including one that ignores SIGTERM. They verify thread shutdown and child reaping
without opening a physical device.


## One-command virtual workspace

Use Python 3.10 or newer. Demo/replay need only Tk. Virtual preparation also
requires Arduino CLI 1.5.1, AVR Core 1.8.6, git, make, cc, pkg-config and libelf-dev.
Install missing prerequisites once; the launcher does not install system packages
or upload firmware.

    sudo apt-get install python3-tk build-essential git pkg-config libelf-dev
    arduino-cli core update-index
    arduino-cli core install arduino:avr@1.8.6
    /usr/bin/python3 tools/studio.py --virtual --prepare
    /usr/bin/python3 tools/studio.py --virtual

The explicit --prepare step may fetch pinned simavr source and builds the runner
and selected ELF with one build job. Its default servo bounds are 1000..2000 us.
Ordinary demo, replay, --check and prepared --virtual launches do not fetch/build.
Source fingerprints plus runner/ELF SHA-256 checks reject stale/tampered cache
files. A failed build invalidates its manifest. Re-run --prepare after firmware
or simulator source changes; cached binaries are trusted local executable files.

    /usr/bin/python3 tools/studio.py --virtual --profile distance --prepare --no-launch
    /usr/bin/python3 tools/studio.py --virtual --profile distance
    /usr/bin/python3 tools/studio.py --virtual --check

Default cache: $XDG_CACHE_HOME/arducore/studio, or ~/.cache/arducore/studio.
Use --cache /path consistently to change it. --cli-config /path/arduino-cli.yaml
selects an existing Arduino CLI configuration during preparation. --check checks
Tk importability and artifact readiness, not whether a desktop display is open.
--no-launch prepares/checks without opening a window. No port discovery occurs.

## Recorded validation report

Test Raporu opens the repository's archived six-profile instruction/stack report.
It shows checkpoint counts, static SRAM, observed stack and minimum observed gap,
the gap budget, artifact hashes and source filename. A gap below the report's
budget is marked red. Baska rapor ac accepts the same report schema, including a
downloaded profile-matrix.json from CI artifacts. Files are read-only, bounded
to 1 MiB and validated before replacing the current table.

This is recorded software evidence, not a live CI status check or proof that
the currently selected ELF matches the report. Compare full hashes in the JSON
when tying evidence to a build. Observed stack use is not an exhaustive bound;
physical tests remain deferred.


## Automatic full-profile virtual test

Connect a prepared full-profile simulator and click Oto Test. No folder dialog is
needed. The tool starts a fresh virtual MCU session, locks manual commands/input
controls and captures its own telemetry. Stop any manual capture first; it is
never silently interrupted. This test does include explicit firmware RESET
commands, unlike the ordinary input presets.

Eleven observed steps cover normal inputs, near obstacle, clearing the alarm,
high temperature, cooling, missing distance echo, input restoration with FAULT
still latched, explicit RESET, invalid temperature, restoration with FAULT still
latched, and another explicit RESET. Each step waits for its transport marker,
then fresh matching telemetry (at least two samples). FAULT restoration checks
hold healthy inputs with FAULT still active before the reset step.

The progress window shows expected/observed state and measurements, per-step
results and the destination. Selecting a row shows its full expected conditions
and observed payload. Each run creates a unique directory under
$XDG_STATE_HOME/arducore/virtual-tests, or ~/.local/state/arducore/virtual-tests:

- report.json: status, reason, per-step evidence, UTC start/end, runner/ELF SHA-256,
  queue-drop count and an explicit hardware_verified=false boundary.
- telemetry.jsonl: the existing replay-compatible host format, including input,
  reset-transmission and automatic-step events. Replay never executes these.

Running/incomplete, passed, failed and cancelled are distinct statuses. An
eight-second startup/step deadline, invalid/disconnected source, dropped events
or storage failure cannot yield a pass. Timing failures can reflect a heavily
loaded host; they do not establish a physical firmware defect. Captures retain
the existing 64 MiB cap. A process crash can leave an incomplete report.

Testi Durdur or closing the progress window during a run cancels it, saves partial
results and stops its virtual child/queued actions. Closing the main window does
the same. After a successful run, the fresh simulator remains available in AUTO
for manual exploration. Automatic runs are currently limited to the full profile.
Physical sensors, actuators, electrical timing and wiring remain unverified.
