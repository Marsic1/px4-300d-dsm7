#!/usr/bin/env python3
"""Arduino serial logger for the PX4-300D boot log (motherboard SERIAL_B header).

Writes everything received from the serial port to a log file and watches a
command file: anything written to it is sent to the NAS.  Prefix a payload with
`SLOW:<delay_ms>:` to send it one byte at a time with that delay (GRUB's serial
console needs ~20-40 ms per character, otherwise it drops keys).

Environment:
  PX4_SERIAL_PORT  serial port (default COM7)
  PX4_SERIAL_LOG   log file (default serial.log)
  PX4_SERIAL_CMD   command file (default cmd.txt)
Requires: pip install pyserial
"""
import os
import time

import serial

PORT = os.environ.get("PX4_SERIAL_PORT", "COM7")
LOG = os.environ.get("PX4_SERIAL_LOG", "serial.log")
CMD = os.environ.get("PX4_SERIAL_CMD", "cmd.txt")

s = serial.Serial(PORT, 115200, timeout=0.05)
time.sleep(2.5)
log = open(LOG, "ab")
t0 = time.time()
log.write(b"\n@@OPEN %.1f@@\n" % 0)
log.flush()
while True:
    d = s.read(8192)
    if d:
        log.write(("\n@@%.2f@@" % (time.time() - t0)).encode() + d)
        log.flush()
    if os.path.exists(CMD):
        try:
            raw = open(CMD, "rb").read()
            os.remove(CMD)
        except Exception:
            continue
        if raw.startswith(b"SLOW:"):
            # SLOW:<delay_ms>:<text>   (use \r for Enter)
            parts = raw[5:].split(b":", 1)
            delay = float(parts[0]) / 1000.0
            text = parts[1]
            for ch in text:
                s.write(bytes([ch]))
                time.sleep(delay)
            log.write(b"\n@@SENT-SLOW %d bytes@@\n" % len(text))
        else:
            s.write(raw)
            log.write(b"\n@@SENT %d bytes@@\n" % len(raw))
        log.flush()
