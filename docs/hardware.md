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

DHT11, stepper/ULN2003, joystick, potentiometer, LDR, IR, buttons, LEDs and LCD
are possible future extensions. Their wiring is not integrated or verified;
the LCD interface is unknown.

Default servo pulses are 1000..2000 us and can be changed at compile time within
500..2500 us; neither the defaults nor accepted bounds are physical calibration.
Changing from v0.7's Servo library endpoints is intentional. See bench-testing.md
for isolated profiles and the future measurement/connection sequence.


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
these distance observations. The board currently contains distance profile 2.

Machine-readable [session evidence](evidence/hardware-2026-12-05/session.json)
includes firmware hashes and unsuccessful attempts; the complete passing UART
[event log](evidence/hardware-2026-12-05/uart-events.jsonl) is retained. Large failed
distance logs have explicitly labeled bounded excerpts and full local-log hashes.
Known-distance targets, threshold sweeps, loss/recovery, other components and the
final integrated system remain pending. No actuator, voltage, PWM waveform or
mechanical accuracy claim follows from these checks.

Next physical setup: point the sensor away from the nearby laptop toward a flat
target approximately 30..50 cm away, without changing powered wiring. Recheck
stream integrity and any unexpected READY banners before attempting a near/far
threshold sweep. No far-target observation has yet been recorded.
