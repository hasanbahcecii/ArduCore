# Development roadmap

## v0.6 baseline: preserved history

The original single-sketch baseline and cross-build evidence are described in
baseline-validation.md. This historical evidence does not validate later code.

## v0.7 software reliability: implemented

- Validate complete frames, recover with a sliding window and RX timestamps.
- Register-level USART0 RX/TX interrupts, bounded queues and explicit loss policy.
- Atomic echo consumption, ordered edges, timeout and stale-data handling.
- Temperature plausibility/freshness, alarm hysteresis and deterministic outputs.
- Latched FAULT, health-gated recovery, logical reset semantics and watchdog.
- Portable core, native unit/integration tests, pinned Uno CI and updated docs.

Local validation is documented in validation.md. No hardware test was performed.
This does not certify sensor accuracy, actuator motion or watchdog/bootloader
interaction. A floating LM35 can still produce plausible values.

## v0.8 isolated bench preparation: implemented in software

- Six compile-time profiles with full-system checks retained by default.
- Python console, status/mode/reset commands, bounded telemetry decoder and JSONL logs.
- ADC0 asynchronous burst acquisition; no analogRead dependency.
- Timer1 OC1A hardware PWM; no Servo dependency, configurable pulse bounds.
- Driver/register tests, all-profile integration tests, host tests and CI matrix.
- Sequential hardware guide to reuse limited wiring, followed by full integration.

## Hardware-free validation infrastructure: implemented

- Production ELF instruction/peripheral tests under pinned headless simavr 1.8.
- Real host CLI via Linux virtual serial port to simulated firmware, with logs.
- Seeded accelerated stress scenarios and machine-readable summaries.
- All-profile source/firmware bundles with source commit and SHA-256 verification.
- CPU-only CI simulation and manual downloadable bundle workflow.

See simulation.md and release.md. These add verification around unchanged v0.8
firmware; the banner remains v0.8. Real hardware coverage remains separate.

## All-profile coverage and bench assistance: implemented

- Actual ELF scenarios across all six profiles with required-input/output checks.
- Instruction-boundary stack observation and unused-SRAM watermark, with a
  512-byte observed-gap CI budget (not an exhaustive upper-bound proof).
- Profile-aware bench helper, explicit output sequencing, JSON/JSONL reports.
- All-profile simulated helper tests and real pyserial through virtual ports.

See memory.md and bench-assistant.md. No physical device was accessed.

## Offline telemetry analysis: implemented

- Local Tk desktop panel with a clearly marked synthetic demo.
- One-command demo/recording/virtual launcher with explicit preparation and artifact hashes.
- Profile-aware virtual sensor presets, no implicit firmware reset, and a read-only report viewer.
- Six-profile automatic acceptance plans with explicit skipped sensor groups.
- Shared GUI/headless acceptance engine, sequential batches and bounded repeats.
- Explicit reset steps, fresh-sample comparisons, cancellation and independent
  JSON/JSONL evidence; hashes tie reports to their recorded telemetry.
- Bounded read-only archive viewer with legacy full-report compatibility.
- Bounded JSONL import, profile/state/alarm filters, summaries and plots.
- Clock-driven replay, seek, speed control, exclusive-create CSV/JSONL exports.
- Explicit local simavr connection, simulated commands and stream capture.
- Software-display GUI, actual-ELF integration and 50000-record regression checks.

See telemetry-studio.md. No physical serial access is implemented by this panel;
simulated/replayed observations do not establish electrical behavior.

## Extended offline evidence: implemented

- Seeded sequential stress across six profiles, with bounded operation journals.
- Validated deterministic replay and explicit failure/cancellation evidence.
- Instruction-level threshold grids and conservative recovery-time brackets.
- Saved report/batch comparison in CLI and Tk, with plan/artifact identity checks.
- CI stores journals and runs a short six-profile stress matrix and boundary sweep.

## In progress: staged hardware validation

Physical checks started on 2026-12-05; see docs/hardware.md. One UART session
passed; HC-SR04 stream/reset diagnosis is unresolved and was deferred at the
owner's request. Three LM35 observation windows are now recorded; calibration and thermal
thresholds remain unverified. Continue to the next isolated component after
identifying its electrical type; no full hardware pass is implied.
Continue docs/bench-testing.md one component at a time. Confirm PWM
waveform/endpoints, ADC reference/accuracy, sensor-loss behavior, integrated power
and watchdog/bootloader recovery. The historical v0.8 software baseline did not
use connected devices; the later partial hardware evidence is kept separate.
Separate tests do not replace a final all-components system test.

## Available stock and later Uno integrations

The owner's 2026-12-05 inventory contains 13 component groups; see
[hardware inventory](hardware.md#available-components-owner-reported-2026-12-05)
and [structured stock record](component-inventory.json). PIR, DC motor/transistor,
LDR, joystick, IR remote, potentiometer, I2C LCD, LED and application buttons are
available according to the owner but not integrated. Timer-driven buzzer tone
also remains a proposed extension, distinct from the existing GPIO driver.
The owner deferred HC-SR04 diagnosis and selected another existing sensor
profile, LM35. Additional feature integration still requires a separate scope. Review resource conflicts before planning simultaneous Uno
integration; no additional feature or physical-test completion is implied here.

## Future portability and extensions

Select an STM32 board before assigning pins/timers and implementing HAL adapters.
Retain portable state/protocol tests and document any wire compatibility change.
Joystick/IR manual commands, LCD, stepper, LDR are optional future
features; no placeholder implementations or implied hardware support are added.
