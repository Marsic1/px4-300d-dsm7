# 07 — Connecting to the SERIAL_B console

The PX4-300D has **no video output**. Its mainboard has a 4-pin TTL serial header silkscreened
**`SERIAL_B`** that carries everything the BIOS, GRUB and Linux print — this is the only way
to see the boot, use the GRUB command line, and rescue a broken loader. This page is the
hardware + software how-to; the recovery commands that use this console are in
`03-boot-chain.md`.

## What you need

- A **USB-to-TTL serial adapter with 3.3 V logic levels** (CP2102, FT232RL, CH340 with the
  3.3 V jumper, etc.), or an Arduino Uno/Nano used as a USB-serial bridge.
  - Do **not** use a USB-to-RS-232 (DB9) adapter: RS-232 levels (±5–12 V) can damage the
    board.
- 3 female-to-female jumper wires (or a 4-pin DuPont connector) that fit the header pins.
- A PC with a serial terminal (PuTTY, Tera Term, `screen`, `picocom`,
  `python -m serial.tools.miniterm`, or the repo's `scripts/pc/serial_daemon.py`).

Serial settings: **115200 baud, 8 data bits, 1 stop bit, no parity, no flow control**
(115200 8N1). Logic level: **3.3 V TTL**.

## Pinout

Looking at the `SERIAL_B` header, the four positions in order are:

| Position | Signal | Meaning |
|---|---|---|
| 1 | *(blank / NC)* | unused — no signal on this pin |
| 2 | **RX** | data **into** the NAS (NAS receives) |
| 3 | **GND** | ground |
| 4 | **TX** | data **out of** the NAS (NAS transmits) |

On board revisions where the header has only 3 pins, the order is **RX, GND, TX**. If your
board looks different, check with a multimeter (GND is easy to find: it is continuous with
the chassis/shield) or trace the silkscreen — the two data pins are at the ends, GND sits next
to RX.

## Wiring

### Option A — USB-to-TTL adapter (recommended)

Cross TX and RX, share GND, **leave VCC/5V/3V3 unconnected** (the NAS is powered by its own
supply; connecting VCC feeds two power supplies into each other):

```
PX4-300D SERIAL_B                                USB-TTL adapter (3.3 V)
┌──────────────────┐                             ┌──────────────────────┐
│ 1  (blank/NC)    │                             │                      │
│ 2  RX  ◄─────────┼─────────────────────────────┤ TX                   │──► USB ──► PC (COM port)
│ 3  GND ──────────┼─────────────────────────────┤ GND                  │
│ 4  TX  ──────────┼────────────────────────────►│ RX                   │
└──────────────────┘                             └──────────────────────┘
                                                    (do not connect VCC)
```

### Option B — Arduino Uno / Nano as a USB-serial bridge

An Arduino's USB-serial chip is wired to the ATmega, so the ATmega must be kept out of the
way: connect the Arduino **RESET pin to GND** (or upload an empty sketch and hold reset).
Then the USB-serial chip drives the header directly. Because the labels on the Arduino
header are from the ATmega's point of view, the wiring is **not** crossed:

| Arduino pin | To `SERIAL_B` |
|---|---|
| **GND** | GND |
| **RX (pin 0)** | **RX** (position 2) |
| **TX (pin 1)** | **TX** (position 4) |
| 5V / 3V3 | not connected |

With the ATmega held in reset the Arduino shows up on the PC as its usual COM port and
behaves like a plain 3.3 V USB-TTL adapter. (If your Arduino is wired with a bridging sketch
instead, follow that sketch's pin assignment; the serial settings stay 115200 8N1.)

## Step by step

1. **Power the NAS off** and unplug it.
2. Open the case and locate the `SERIAL_B` header on the mainboard.
3. Wire it as in Option A or B. Connect **GND first**, then the two data lines. Double-check
   that no VCC wire is connected.
4. Plug the adapter into the PC. Find its port name:
   - Windows: Device Manager → *Ports (COM & LPT)* (e.g. `COM7`),
   - Linux: `/dev/ttyUSB0` (or `/dev/ttyACM0`),
   - macOS: `/dev/cu.usbserial-*` / `/dev/cu.wchusbserial-*`.
5. Open a terminal at **115200 8N1, flow control None**, and enable logging to a file if you
   want a boot log. Examples:
   - **PuTTY (Windows)**: Session → Connection type *Serial*, Serial line `COM7`, Speed
     `115200`; Connection → Serial → 8 data bits, 1 stop bit, parity None, flow control None;
     Session → Logging → *All session output* to a file.
   - **Tera Term (Windows)**: Setup → Serial port → `COM7`, `115200`, 8-N-1, flow control none.
   - **Python (any OS, pyserial)**: `python -m serial.tools.miniterm COM7 115200`
     (exit with `Ctrl-]`).
   - **Linux/macOS**: `picocom -b 115200 /dev/ttyUSB0` or `screen /dev/ttyUSB0 115200`
     (`Ctrl-A K` to quit).
   - **Repo logger**: `set PX4_SERIAL_PORT=COM7` (default is already `COM7`) and run
     `python scripts/pc/serial_daemon.py` — it logs everything to `serial.log` and accepts
     typed commands through `cmd.txt` (see below).
6. **Power the NAS on.** Within a few seconds you should see BIOS POST text (memory count,
   controller listing, "Press DEL to enter SETUP"). If nothing appears, see Troubleshooting.
7. To enter the **BIOS setup** you normally need a **USB keyboard** (mash `Del` right after
   power-on): the serial port reliably shows POST and GRUB output, but do not count on the
   BIOS accepting keyboard input over serial.
8. At **`GNU GRUB`** the GRUB menu is shown on serial and accepts keyboard input:
   - arrow keys / Enter choose a menu entry,
   - press `c` for the `grub>` command line (see `03-boot-chain.md` → Recovery for the
     commands to boot ARC3 or DSM by hand).
   GRUB's serial driver drops characters sent too fast: type slowly (or use
   `python scripts/pc/grub_ctl.py cmd "…"`, which sends at 30 ms per character).

Note: opening the serial port resets the Arduino/USB-TTL adapter (DTR/RTS pulse), so start
the terminal/logger **before** powering or rebooting the NAS — `serial_daemon.py` waits 2.5 s
after opening for this reason. Only one program can own the port at a time.

## What you should see on a healthy boot

```
GNU GRUB  version 2.12
… menu (DSM Direct Mode, Arc DSM Mode, Arc Config Mode, Update, Recovery, …) …
Loading Arc Kernel ...              <- from ARCBOOT ~0.2–0.4 s after Enter
Loading Arc Initramfs ...           <- ~2.4–2.6 s
Booting...
… (ARC initrd; quiet) …
Linux version 4.4.302+ … kexecboot  <- DSM kernel started by ARC
… (DSM kernel; quiet because loglevel=0) …
login:
```

With `loglevel=0` (set by the quiet patch, `config/grub.cfg.arc148-quiet`) the ARC and DSM
kernel messages are suppressed on the serial port; the GRUB lines, the BIOS POST and the final
`login:` still appear. If you want to see the full kernel logs temporarily, boot once from the
`grub>` prompt without `loglevel=0` (see `03-boot-chain.md`), or remove the quiet patch from
`grub.cfg`.

## Repo helpers that use the serial port

`scripts/pc/` (configure the NAS with `PX4_HOST`, `PX4_USER`, `PX4_PASS`; serial port with
`PX4_SERIAL_PORT`, default `COM7`):

| Script | What it does |
|---|---|
| `serial_daemon.py` | owns the port, appends everything to `serial.log`, sends whatever is written to `cmd.txt` (prefix `SLOW:<ms>:` to send byte-by-byte, needed for GRUB) |
| `grub_ctl.py catch` | waits for `GNU GRUB`, spams `c`, reports when `grub>` appears |
| `grub_ctl.py cmd "<text>"` | sends one command to the `grub>` prompt through the daemon |
| `reboot_watch.py` | reboots the NAS over SSH and prints boot markers with timestamps plus time-to-SSH |

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Nothing at all on the terminal | wrong COM port; adapter not in 3.3 V mode; TX/RX swapped; NAS not powered; port already opened by another program (close PuTTY before starting the daemon) |
| Garbage characters | wrong baud rate (must be 115200) or an RS-232-level adapter instead of TTL |
| BIOS text appears, but keys do nothing | BIOS setup needs a USB keyboard; only GRUB takes input over serial |
| GRUB menu appears but typed commands are dropped/garbled | characters sent too fast — type slowly or use `grub_ctl.py` / `SLOW:30:` |
| Text appears only while touching the cable | loose jumper or wrong pin; re-seat the wires (GND first) |
| Works, then stops after the kernel starts | expected with `loglevel=0`; boot without the quiet cmdline to see kernel messages |
| Arduino IDE Serial Monitor shows nothing or garbled text | set it to 115200; if the Arduino is used as a bridge, the ATmega must be held in reset; prefer a real terminal (PuTTY, miniterm) or `serial_daemon.py`, which set 8N1/no-flow explicitly |
