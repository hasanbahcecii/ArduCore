# Telemetry Studio

Local Tk panel for recordings and the existing AVR simulator. It never opens a
physical serial port. Firmware/protocol remain v0.8.

## Ubuntu setup

```sh
sudo apt-get install python3-tk
/usr/bin/python3 tools/host/dashboard.py --demo
/usr/bin/python3 tools/host/dashboard.py --file session.jsonl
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
is not an acknowledgement. There are no GUI sensor controls.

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
