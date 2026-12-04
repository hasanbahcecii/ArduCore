# Hardware and peripheral ownership

Target: Arduino Uno R3, ATmega328P at 16 MHz. The original software baseline
used no attached hardware. Physical validation started on 2026-12-05; its limited
results are recorded below. Full-system electrical and actuator validation remains
pending.

| Component | Uno pin | Current implementation |
| --- | --- | --- |
| HC-SR04 TRIG | D4 | Digital output, 2 us low + 10 us high trigger |
| HC-SR04 ECHO | D6 / PD6 / PCINT22 | PCINT2 edge timing |
| Active buzzer | D7 | Digital on/off; no tone timer |
| SG90 servo | D9 | Custom Timer1 OC1A PWM; logical 0/180 commands |
| LM35 | A0 | Interrupt-driven four-sample burst, nominal AVcc=5 V |

Ownership: Arduino Timer0 for timekeeping; custom Timer1 PWM; custom USART0 RX/UDRE
interrupts for UART; PCINT2 for echo; watchdog reset mode for loop supervision.
HardwareSerial must not be added alongside the custom UART driver.

D9 maps to PB1/OC1A on Uno. Timer1 is configured for mode 14, /8 and
TOP=39999 (nominal 50 Hz); no Servo library or Timer1 ISR is used. D5 must not be assumed to be the Timer1 input-capture pin. ADC0 uses AVcc, /128 (125 kHz) and ADC_vect; its first conversion is
discarded before a four-reading sum. Current register
identifiers are checked against the ATmega328/P datasheet and Arduino Uno pin
variant mapping; this does not verify physical wiring.

Sources:
- [ATmega328/P datasheet](https://docs.arduino.cc/resources/datasheets/Atmel-42735-8-bit-AVR-Microcontroller-ATmega328-328P_Datasheet.pdf)
- [Arduino standard AVR pin variant](https://github.com/arduino/ArduinoCore-avr/blob/1.8.6/variants/standard/pins_arduino.h)
- [avr-libc watchdog initialization](https://avrdudes.github.io/avr-libc/avr-libc-user-manual/group__avr__watchdog.html)

FAULT commands buzzer on and servo 0 degrees. IDLE/MANUAL/AUTO command neutral
outputs; ALARM commands buzzer on and servo 180 degrees. Mechanical meaning,
servo endpoints, power supply, startup transients and SG90 integrated behavior
remain unverified. Servo commands are not proof of position feedback.

LM35 plausibility accepts a four-sample sum from 1 through 1227 (approximately
above 0 through 150 C). Grounded/zero and above-range values are invalid. Actual
0 C operation is outside this application policy. A disconnected analog input
can float into the accepted range; a dedicated detection circuit or biasing
and calibration policy may be necessary for reliable disconnect detection.

HC-SR04 absence/no echo becomes unavailable data. An absent echo may also be
caused by target geometry; FAULT indicates unavailable measurement, not a
proven electrical disconnection.

Joystick, potentiometer, LDR, IR, buttons, LEDs, PIR, DC motor control and LCD
are possible future integrations from the owner-reported stock below. Their
application wiring and behavior are not implemented or verified. The owner
reports an I2C LCD; its controller, address and size are unconfirmed. DHT11 and
stepper/ULN2003 were mentioned in earlier extension ideas but are not reported
available in this stock list.

Default servo pulses are 1000..2000 us and can be changed at compile time within
500..2500 us; neither the defaults nor accepted bounds are physical calibration.
Changing from v0.7's Servo library endpoints is intentional. See bench-testing.md
for isolated profiles and the future measurement/connection sequence.


## Available components (owner reported, 2026-12-05)

The owner confirmed the following stock groups and intended usage. Quantities,
module variants and electrical ratings were not provided. This inventory does
not declare firmware support, completed physical tests or simultaneous operation
of every item on the Uno. The machine-readable counterpart is
[component-inventory.json](component-inventory.json).

| Available component | Intended role | Owner-proposed technique | Current project support / limits |
| --- | --- | --- | --- |
| HC-SR04 | Obstacle detection | Timer interrupt | Existing driver: PCINT2 edge capture with micros() timestamps; distance stability validation is incomplete. |
| PIR | Area monitoring | External interrupt | Not integrated; exact module model not reported. |
| DC motor + transistor | Fan/actuator simulation | PWM via timer registers | Not integrated; motor, transistor and supply ratings not reported. |
| Servo | Direction indicator | PWM | Timer1 OC1A PWM implemented; actual servo model and mechanical calibration not confirmed. |
| LM35 | Temperature | ADC | Interrupt-driven four-sample ADC driver implemented; physical accuracy test pending. |
| LDR | Light level | ADC | Not integrated. |
| Joystick | Manual override | Two ADC channels + button | Not integrated; analog axes and button behavior not verified. |
| IR remote | Mode control | Interrupt + protocol | Not integrated; receiver availability/model and remote protocol not confirmed. |
| Potentiometer | Speed/threshold setting | ADC | Not integrated; resistance/value not reported. |
| Buzzer | Status signal | Timer-driven tone | Current active-buzzer driver uses D7 GPIO on/off; timer-driven tone is not implemented and actual active/passive type is unconfirmed. |
| LCD | Telemetry | I2C | Not integrated; I2C is owner-reported, controller/address/display size unconfirmed. |
| LED | Status indication | GPIO | Application status-LED feature not integrated; quantity/specifications unreported. |
| Buttons | Mode/reset | Interrupt | Application button inputs not integrated; quantity/contact behavior unreported. |

The proposed techniques are kept separate from the current drivers: HC-SR04
currently uses pin-change interrupt edge capture rather than a new timer-capture
implementation, and the current buzzer driver is active-buzzer GPIO on/off,
not timer-driven tone. Servo code targets the baseline pulse interface; the
stock servo model was not identified. I2C is the reported LCD interface, not a
verified controller/address. An IR remote does not itself confirm the presence
of a compatible receiver.

Additional integrations require a Uno pin, ADC/I2C, interrupt and timer budget
review before wiring or implementation. The inventory adds no pin assignments
and does not change the pending sensor/power/reset isolation step.

## Physical session: 2026-12-05 (Europe/Istanbul)

A user-identified Uno with a CH340 USB bridge and an HC-SR04 was connected.
The user confirmed 5V/GND/TRIG=D4/ECHO=D6; wiring and supply voltage were not
independently measured. The bootloader reported signature 0x1e950f. No external
power, servo or buzzer was reported connected. This is partial hardware evidence.

UART profile 1 was compiled with CLI 1.5.1/core 1.8.6 (5792 bytes flash, 759 bytes
static SRAM). System avrdude 7.1 verified all 5792 flash bytes. One clean physical
session passed 14 checks with 22 valid samples: startup AUTO, disabled readings
at -1, periodic telemetry, IDLE/AUTO/MANUAL/ALARM transitions, logical RESET to
AUTO, status-request telemetry, rejection of a bad-checksum mode frame and a
subsequent valid command. Final IDLE was observed. RX errors, TX drops and startup
invalid-event count were all zero in this run; periodic sample intervals were
0.5019..0.5023 seconds. A sent frame is not an ACK; subsequent telemetry supplies
the observation. The RESET command changes application mode, not MCU power.

Earlier attempts are retained: one had a stable pre-existing RX error count of
two; another used an insufficient 3.5-second startup window; other opens saw
incomplete fragments. A USB power cycle and startup/decoder changes preceded the
clean run. Its zero startup-invalid count means no malformed bytes were ignored
in the passing run. These observations do not establish the root cause or prove
repeated-start/long-duration reliability.

Distance profile 2 was compiled (7258 flash/763 static SRAM bytes), written and
fully verified with avrdude 7.1. A settled passive read captured two 10.4 cm
samples with ALARM=true/state=3 and error/drop counters zero. The user subsequently
confirmed a laptop approximately 10 cm in front of the sensor, consistent with
those two readings. The reference was approximate, not a measured calibration.
A malformed line then contained a new READY startup banner inside truncated telemetry. A board
restart is a possibility, but power, watchdog and host reset causes were not
measured or distinguished. That observation failed the stream check: it is not
a sensor test pass, calibration or threshold verification. Another attempt
exhausted its bounded read budget without valid telemetry. No serial mode commands were sent during
these distance observations. The board contained distance profile 2 at that point; see the later baseline
comparison below for the current image.

Machine-readable [session evidence](evidence/hardware-2026-12-05/session.json)
includes firmware hashes and unsuccessful attempts; the complete passing UART
[event log](evidence/hardware-2026-12-05/uart-events.jsonl) is retained. Large failed
distance logs have explicitly labeled bounded excerpts and full local-log hashes.
Known-distance targets, threshold sweeps, loss/recovery, other components and the
final integrated system remain pending. No actuator, voltage, PWM waveform or
mechanical accuracy claim follows from these checks.

The user then aimed the sensor at a far target (approximately 30..50 cm).
The next opened session produced 12 valid samples spanning 49.6..50.4 cm, AUTO
and alarm=false; RX/TX-drop counters were zero. A malformed telemetry line then
contained another READY banner. This run failed stream integrity despite the
plausible distance readings. Reopening resets the board, so this does not prove
a continuous ALARM-to-AUTO clearing transition. See the retained
[far-target report](evidence/hardware-2026-12-05/distance-far-report.json) and
[events](evidence/hardware-2026-12-05/distance-far-events.jsonl).

ModemManager and brltty were inactive when checked. No USB reset/disconnect
entries appeared in the inspected recent kernel-log excerpt. These host checks
do not rule out MCU-only resets, supply problems or firmware issues.

A separate bounded diagnostic held requested DTR/RTS false, changed neither
control line after opening, waited three seconds, cleared the input buffer and
observed for 30 seconds without sending serial commands. Its result follows;
the setup excludes explicit reset pulses from the test during the window, but
cannot identify electrical/reset causes by itself.

The fixed-control-line window failed: 55 valid samples, 5 malformed events
and 2 READY banner occurrences after settling. Error: stream integrity or state expectation failed. The sensor stream
is not declared stable; sensor/power/reset isolation remains the next step.

See the [fixed-line diagnostic report](evidence/hardware-2026-12-05/distance-fixed-lines-report.json)
and its complete [event log](evidence/hardware-2026-12-05/distance-fixed-lines-events.jsonl).

To compare the same wiring, UART-only profile 1 was restored with avrdude 7.1
and all 5792 bytes were verified. It was then read for the same 30-second window
with DTR/RTS held false and no commands sent. That comparison used UART profile 1 with HC-SR04 acquisition disabled; the
later USB-only test below records the current image.

The UART comparison window passed: 60 valid samples, no malformed events or
READY banners after settling, and zero RX errors/TX drops. This contrasts with
the failed distance window but does not establish a software or electrical cause.

See the [UART comparison report](evidence/hardware-2026-12-05/uart-fixed-lines-report.json)
and complete [events](evidence/hardware-2026-12-05/uart-fixed-lines-events.jsonl).


## USB-only isolation: 2026-12-05

The owner confirmed only the Uno and USB cable remained connected. UART profile
1 was read for 30 seconds with requested DTR/RTS held false, no changes after
opening, no serial commands and a three-second settling interval. All 60 samples
were valid AUTO telemetry with disabled readings at -1, no malformed events or
READY banners after settling, and zero RX errors/TX drops. The capture helper
had inherited the previous setup label; the archived UART report explicitly
corrects this metadata only and retains the original local-report hash.

Distance profile 2 was then written using avrdude 7.1 and all 7258 bytes were
verified. It was observed under the same USB-only setup for 30 seconds. With no
HC-SR04 connected, the expected post-startup condition is latched FAULT, alarm
true and dist=-1, not a healthy distance or AUTO. No mode or RESET command was
sent to bypass that fault. The result was:

- 60 valid samples; all were the expected missing-sensor FAULT.
- dist=-1, temp=-1, alarm=true; zero RX errors/TX drops.
- No malformed events or READY banners after settling.

Both USB-only profile windows passed their recorded checks. The failing attached
sensor windows have therefore not been reproduced in this limited bare-board
comparison. This narrows the next investigation to the sensor-connected active
acquisition conditions, but does not establish a sensor, wiring, supply or
firmware root cause or certify long-term stability.

Next isolation setup, only with USB power disconnected: connect HC-SR04 VCC to
5V, GND to GND and TRIG to D4, leaving ECHO disconnected. Compare this condition
before restoring the ECHO-to-D6 connection. The subsequent three-wire result
is recorded below.

The board now contains distance profile 2. Sensor accuracy, a real unplug/recovery
transition in one persistent session and full-system operation remain unverified.
Reports and complete events: [USB-only UART](evidence/hardware-2026-12-05/bare-uart-report.json),
[UART events](evidence/hardware-2026-12-05/bare-uart-events.jsonl),
[USB-only distance](evidence/hardware-2026-12-05/bare-distance-report.json),
[distance events](evidence/hardware-2026-12-05/bare-distance-events.jsonl).


## Three-wire HC-SR04 isolation: 2026-12-05

After the instructed USB-off change, the owner confirmed ready with HC-SR04
VCC=5V, GND=GND and TRIG=D4; ECHO remained disconnected. Wiring was not independently
measured. The already verified distance profile 2 was retained. A three-second
settle preceded a 30-second read with no commands or control-line changes after
opening. Missing echo is expected to retain FAULT/alarm=true/dist=-1; it is not
an actual distance measurement or a sensor-disconnect transition test.

Result: **failed**; 57 valid samples, 2 malformed events and 2 READY banners after
settling. Stream clean: False; expected missing-echo FAULT throughout: False.

The fault cannot be attributed only to an attached ECHO line by this observation.
Supply/TRIG wiring and reset behavior remain to be isolated. Reconnecting ECHO
or declaring sensor stability is deferred.

The board still contains distance profile 2. See the [three-wire report](evidence/hardware-2026-12-05/three-wire-report.json)
and complete [events](evidence/hardware-2026-12-05/three-wire-events.jsonl).


## Powered-idle HC-SR04 isolation: 2026-12-05

With USB removed for the wiring change, the owner was instructed to retain
VCC=5V/GND=GND, remove the sensor TRIG wire from Uno D4 and attach that wire to a
free Uno GND pin. D4 and ECHO were left unconnected. The owner confirmed ready;
pin labels, voltage and actual logic levels were not independently measured.
The unchanged, previously verified distance firmware continued its D4 pulses
only on an unloaded Uno pin; it could not intentionally trigger the disconnected
sensor TRIG input. No firmware upload, serial command or control-line change
after opening was performed for this check.

After three seconds of settling, a 30-second read expected missing-echo FAULT,
alarm=true and dist=-1. Result: **passed_for_recorded_window**; 60 valid samples, 0 malformed events and
0 READY banners after settling. Stream clean: True. Expected FAULT throughout: True.

This powered-idle window did not reproduce the failing D4-triggered three-wire
condition. It narrows the next comparison to triggering-related wiring, module
operation and supply behavior, without establishing a root cause or proving
power quality. Inspect the wiring and supply under triggering before restoring
ECHO or proceeding with distance threshold tests.

Distance profile 2 remains on the board. See the [powered-idle report](evidence/hardware-2026-12-05/powered-idle-report.json)
and complete [events](evidence/hardware-2026-12-05/powered-idle-events.jsonl).


## HC-SR04 software diagnostics and deferral: 2026-12-05

The owner asked to proceed without a wiring photograph and explicitly confirmed
ECHO=D6 connected. The full-connection recheck must not be treated as an
ECHO-disconnected test: the inherited helper expected missing echo, which was
not applicable. Its 57 samples still contained 3 malformed events and one READY
occurrence, so the independent stream-integrity failure remains recorded.
Earlier setup labels were based on the owner's ready responses to instructions,
not independent wiring measurements; no stronger wiring inference is made.

Temporary workspace-only firmware variants were then built, uploaded and flash
verified without editing the production repository firmware:

| Diagnostic | Samples / 30 seconds | Malformed / READY | Recorded result |
| --- | --- | --- | --- |
| Echo interrupt disabled, original D4 pulses retained | 60 | 0 / 0 | Clean unavailable-reading FAULT; intentionally no distance capture |
| Echo IRQ enabled with D6 input pull-up | 52 | 7 / 2 | Failure remained; not adopted as a fix |
| Original capture plus IRQ/uptime/SRAM boot counters | 59 | 1 / 1 | Uptime regressed once; observed boot sequences 14,15 |
| Same counters with Linux TIOCEXCL port exclusion | 55 | 4 / 3 | Uptime regressed three times; observed boot sequences 48,49,51,52 |

The counter samples advanced by about ten IRQs per 500 ms during normal periods
(approximately 20 IRQs/second); these observations do not demonstrate an interrupt
storm. Uptime regressions, boot-sequence changes and new startup banners support
repeated application starts. The SRAM marker is not power-persistent and does
not identify watchdog, brownout or external-reset causes. Zero reset_flags is
also inconclusive because a bootloader can clear MCUSR. TIOCEXCL excluded new
ordinary-user opens during that window, rather than relying only on pyserial's
advisory flock; the failure still occurred. None of these comparisons establishes
a final hardware or firmware root cause, and none is a completed sensor accuracy
or threshold test.

The owner then explicitly requested stopping HC-SR04 diagnosis and moving to
another sensor. HC-SR04 remains **unresolved/deferred**, not passed. The temporary
variants were removed from the board by writing the unchanged production
**temperature profile 3**, with all 6402 bytes verified using avrdude 7.1. This
is preparation for LM35 only: no connected-temperature-sensor validation was
performed, and any floating A0 reading is not a temperature measurement.

Current next step: identify the actual LM35 package/pinout, connect it with USB
power removed and test temperature profile 3. No further HC-SR04 diagnostics are
scheduled without another request. Diagnostic reports/events and exact source
changes are indexed in [session.json](evidence/hardware-2026-12-05/session.json)
and [diagnostic-variants.json](evidence/hardware-2026-12-05/diagnostic-variants.json).


## LM35DZ wiring preparation: 2026-12-05

The owner reported the marking `89015 LM35DZ`; LM35DZ identifies the requested
sensor model. The remaining marking is preserved without inferring a production
batch/date. The TI LM35 datasheet (SNIS159H, section 5, LP/TO-92) assigns pin 1
to +VS, pin 2 to VOUT and pin 3 to GND. With the flat marked face toward the
operator and the three leads pointing down, connect left-to-right:

| Sensor lead | Uno connection |
| --- | --- |
| Left, pin 1, +VS | 5V |
| Middle, pin 2, VOUT | A0 |
| Right, pin 3, GND | GND |

Disconnect USB and remove the HC-SR04 wiring before making these connections.
Restore USB only after wiring. The already verified standard temperature profile
3 remains on the board. Identification and wiring instructions are preparation;
no connected LM35 sample or physical temperature accuracy has yet been verified.
Source: [TI LM35 datasheet, pin configuration](https://www.ti.com/lit/ds/symlink/lm35.pdf#page=3).


## Initial LM35DZ observation: 2026-12-05

The owner confirmed ready after the LM35DZ wiring instruction and HC-SR04
removal. This was not an independently measured pin/voltage inspection. The
unchanged temperature profile 3 (6402 bytes, flash previously verified) was read
at 9600 baud for 30 seconds after a three-second settle. DTR/RTS remained false,
no serial commands were sent, and Linux TIOCEXCL excluded new ordinary-user
opens during the recorded window. Distances must stay unavailable (-1).

Result: **failed**; 60 valid telemetry samples, 60 available temperature readings,
0 malformed events and 0 READY banners after settling. Stream clean: False.

Reported temperature: 18.6..31.2 C (mean 23.782 C); observed states: [1].

No full sensor pass is declared. In this run, all 60 frames were valid and no
READY message appeared, but the strict zero-counter check failed because RX
errors were already 1 in the first sample and remained 1 throughout; TX drops
were zero. No new RX-counter increment was observed, and the earlier error's
cause/timing is unknown. This does not justify reporting zero lifetime RX errors.
The 18.6..31.2 C spread is substantial; no controlled stimulus or reference
measurement was available, so accuracy, wiring integrity and signal stability
are not proven. A gentle finger-warming response is the next separate check.
The [derived assessment](evidence/hardware-2026-12-05/lm35-initial-assessment.json)
keeps these conclusions separate from the unmodified failed strict capture report.

Reports and complete events: [LM35 initial report](evidence/hardware-2026-12-05/lm35-initial-report.json)
and [event log](evidence/hardware-2026-12-05/lm35-initial-events.jsonl).
HC-SR04 remains deferred at the owner's request; this test does not resume it.


## LM35DZ finger-held observation: 2026-12-05

The owner confirmed holding the plastic sensor body after the requested 20..30
seconds of finger warming, and was asked to keep holding during capture without
touching leads. Contact temperature/timing were not independently measured.
The same production profile 3 was read for 30 seconds after settling, without
commands or firmware changes, with fixed requested DTR/RTS and TIOCEXCL.

Recorded strict capture status: **observations_passed_calibration_pending**. Samples: 60; malformed events: 0;
READY occurrences after settling: 0. The raw strict result is preserved rather
than changed after inspecting counter history.

| Recorded window | Temperature range (C) | Mean (C) | Median (C) | Standard deviation (C) |
| --- | --- | --- | --- | --- |
| Initial, no controlled stimulus | 18.6..31.2 | 23.7817 | 23.9000 | 2.8736 |
| Owner-confirmed finger held | 22.7..26.6 | 24.3517 | 23.9000 | 1.2073 |

The held-window mean minus the initial-window mean was +0.5700 C. These are two
separate recorded windows, not a continuously captured heating curve, formal
causality test or calibrated temperature comparison.

RX counter first/last: 0/0; changed during this window: False. TX-drop values: [0].

No reference thermometer or measured ADC reference was used; finger contact can
also affect mechanical contact/noise. Sensor calibration, robust signal stability,
35 C entry/33 C clearing transitions and final integration remain unverified.
A separate hands-off cooling observation is the next comparison, not a repeat
of the deferred HC-SR04 diagnosis.

Complete [report](evidence/hardware-2026-12-05/lm35-warming-report.json),
[events](evidence/hardware-2026-12-05/lm35-warming-events.jsonl) and
[comparison](evidence/hardware-2026-12-05/lm35-warming-comparison.json).


## LM35DZ hands-off observation and stage summary: 2026-12-05

The owner confirmed ready after being asked to release the plastic body and wait
30 seconds; actual release/contact timing was not independently measured. A
separate settled 30-second profile-3 read used no commands or firmware changes,
fixed requested control lines and Linux TIOCEXCL.

Strict capture status: **observations_passed_calibration_pending**; samples: 60; malformed events: 0; READY occurrences
after settling: 0. RX counter first/last: 0/0, changed during window: False.

| Window | Samples | Range (C) | Mean (C) | Median (C) | Standard deviation (C) |
| --- | --- | --- | --- | --- | --- |
| Initial | 60 | 18.6..31.2 | 23.7817 | 23.9000 | 2.8736 |
| Finger held | 60 | 22.7..26.6 | 24.3517 | 23.9000 | 1.2073 |
| Hands off | 60 | 20.4..29.4 | 24.3367 | 24.2000 | 2.4695 |

Held-minus-initial mean: 0.57 C; hands-off-minus-held mean: -0.015 C.

These are separate windows with owner-reported stimuli, not a continuously
recorded controlled temperature ramp. Available plausible numbers and mean
changes do not establish calibration, room temperature or a convincing sensor
thermal response in the presence of the initial variation. No reference
thermometer/AVcc measurement or 35 C entry/33 C clearing transition was captured.
The first window's nonzero initial RX count remains documented separately;
its raw failed strict criterion has not been overwritten.

This completes the three initial LM35 observation windows. Further accuracy,
stability and threshold checks remain pending; they do not block moving to the
next isolated component. HC-SR04 remains deferred. The board still contains
standard temperature profile 3, with no diagnostic firmware changes.

Complete [cooling report](evidence/hardware-2026-12-05/lm35-cooling-report.json),
[event log](evidence/hardware-2026-12-05/lm35-cooling-events.jsonl) and
[three-window comparison](evidence/hardware-2026-12-05/lm35-three-window-comparison.json).


## Buzzer preparation: 2026-12-05

The owner reported `TMBA12A05`. No exact manufacturer match for that spelling
was established. A manufacturer-authored Jiangsu Huawha/Huaneng specification
for the similar `TMB12A05` describes an electromagnetic active buzzer, nominal
5 V, maximum operating current 30 mA. This related reference is not silently
substituted for the owner-reported marking; confirmation is pending.

Arduino publishes 20 mA DC per I/O pin for Uno Rev3. The candidate 30 mA load
is therefore planned for an external transistor driver, not direct D7 load
current. The available transistor's exact type and supporting circuit parts
are not yet identified. No transistor pinout or final wiring is assigned here.
The existing buzzer firmware controls active-buzzer enable by D7 GPIO; it does
not implement passive-buzzer timer tone.

Profile 4 compiled successfully (6110 flash/759 static SRAM bytes), but has not
been uploaded and no buzzer sound test has run. Temperature profile 3 remains
on the board. Next: confirm the exact marking and driver components, then wire
with power removed and perform bounded on/off checks.

Sources: [manufacturer TMB12A05 specification](https://atta.szlcsc.com/upload/public/pdf/source/20241025/8A17FE04D767D19A35A06DEF9A82AB1E.pdf),
[Arduino Uno Rev3 published specifications](https://store.arduino.cc/products/arduino-uno-rev3/).


## Buzzer model confirmation and manual-test plan: 2026-12-05

The owner corrected the marking to **TMB12A05** and described a bare two-lead
part with one long and one short lead. The prior spelling remains historical;
the specific manufacturer is not independently identified. The model matches
the referenced 5 V active-buzzer specification family. Use the positive-terminal
marking for polarity rather than inferring it solely from trimmed lead length.

The next planned check is a brief manual sound test powered from the Uno's 5 V
supply rail, not an I/O pin: disconnect USB, remove LM35 wiring, connect the
marked buzzer + terminal to 5V and the other terminal to GND, then briefly restore
USB to listen and remove USB again. No software command can switch off a buzzer
wired directly across the supply. This has **not yet been performed or reported**.

D7 remains unconnected to the load. Its later controlled test needs an identified
external transistor driver and appropriate supporting parts. The buzzer profile
is compiled only; temperature profile 3 remains on the board. A rail-powered
sound observation alone will not verify D7 actuation or the application profile.


## TMB12A05 manual sound result: 2026-12-05

The owner reported a continuous "biiiiiip" after the planned 5V/GND supply-rail
connection, then disconnected USB. This confirms audible operation by owner
observation only; it is not an independently recorded acoustic/electrical test.
Sound level, frequency and current were not measured. No GPIO pin supplied the
load and no firmware command controlled it, so D7 switching and the transistor
driver remain unverified. The buzzer profile is compiled only; temperature
profile 3 is still the last uploaded production image. USB is reported removed.

Next: identify the available transistor and resistor/protection parts, then wire
with power off for a bounded D7 on/off test. The [manual sound report](evidence/hardware-2026-12-05/buzzer-manual-sound-report.json)
keeps this result separate from application-control validation.


## LM35DZ stationary retest: 2026-12-05

The owner requested repeating the temperature test and deferring buzzer driver
work (supporting parts were reported available, without specific transistor
identification). After instructions to reconnect LM35DZ, remove the buzzer and
wait one minute hands off away from laptop exhaust, the owner confirmed ready.
Actual wiring/voltage/ambient conditions were not independently measured.

The unchanged temperature image was read for 60 seconds after settling. Of 120
valid profile-3 frames, 98 contained available temperatures spanning 0.1..32.4 C
and 22 reported temp=-1. The reported mean 19.663 C excludes those unavailable
samples and is not a room-temperature estimate. States included AUTO and latched
FAULT. There were no malformed frames or READY messages in this production
window. This retest **failed** signal availability/stability; a previous isolated
window's plausible values must not be generalized into a sensor pass.

RX counter first/last: 1/1; changed during this window: False.

A temporary standard Arduino analogRead(A0) comparison sketch was compiled
(3800 bytes), but its upload lost synchronization and flash verification failed.
A capture was mistakenly started before successful upload verification, then
stopped; no valid comparison report was produced, and its data are excluded.
No conclusion about the custom ADC driver versus analogRead follows from this
attempt. The unchanged production temperature image was immediately restored;
all 6402 bytes were written and verified using avrdude 7.1. No repository
firmware was changed. The attempt and diagnostic source are retained for audit.

The owner reported no multimeter. Next proposed control, only with USB removed:
disconnect the LM35 and connect A0 directly to GND, then restore USB. Expected
application behavior is unavailable temperature (-1) and FAULT after startup.
This checks consistency with a grounded input; the current telemetry does not
expose raw ADC counts, so temp=-1 alone cannot prove an exact ADC code of zero
or calibrate the ADC. This control has not yet been executed. No additional
heating test is requested at this stage.

Reports: [60-second retest](evidence/hardware-2026-12-05/lm35-retest-baseline-report.json),
[complete events](evidence/hardware-2026-12-05/lm35-retest-baseline-events.jsonl),
[assessment](evidence/hardware-2026-12-05/lm35-retest-baseline-assessment.json),
[aborted comparison and restoration](evidence/hardware-2026-12-05/lm35-analogread-attempt.json).
