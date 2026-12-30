#!/usr/bin/env python3
"""PX4-300D front-panel LCD backlight control (userspace, no kernel module).

The backlight is driven by Fintek F71808E Super-I/O GPIO30/31/32 (bank 30, LD 0x06):
  GPIO30 = low, GPIO31 = medium, GPIO32 = high, all 0 = off
(same pins the lenovoEMC-300d turn-off-lights.sh drives through gpio-f7188x).
Access is plain Super-I/O config-space I/O through /dev/port:
  unlock 0x87 x2 on 0x2e -> select LD 0x06 (reg 0x07) -> bank regs 0xc0 dir / 0xc1 out -> lock 0xaa
Requires root (for /dev/port).
"""
import os

SIO_BASE = 0x2E
SIO_UNLOCK = 0x87
SIO_LOCK = 0xAA
REG_LD = 0x07
LD_GPIO = 0x06
REG_DIR = 0xC0
REG_OUT = 0xC1
MASK = 0x07

LEVEL_BITS = {'off': 0x00, 'low': 0x01, 'medium': 0x02, 'high': 0x04}
BITS_LEVEL = {v: k for k, v in LEVEL_BITS.items()}


class Backlight:
    def __init__(self, base=SIO_BASE):
        self.base = base
        self.fd = None

    def open(self):
        self.fd = os.open('/dev/port', os.O_RDWR)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _inb(self, port):
        return os.pread(self.fd, 1, port)[0]

    def _outb(self, port, val):
        os.pwrite(self.fd, bytes([val & 0xFF]), port)

    def _idx_read(self, reg):
        self._outb(self.base, reg)
        return self._inb(self.base + 1)

    def _idx_write(self, reg, val):
        self._outb(self.base, reg)
        self._outb(self.base + 1, val & 0xFF)

    def _enter(self):
        self._outb(self.base, SIO_UNLOCK)
        self._outb(self.base, SIO_UNLOCK)
        self._idx_write(REG_LD, LD_GPIO)

    def _exit(self):
        self._outb(self.base, SIO_LOCK)

    def get_bits(self):
        self._enter()
        try:
            return self._idx_read(REG_OUT) & MASK
        finally:
            self._exit()

    def set_bits(self, bits):
        self._enter()
        try:
            dirv = self._idx_read(REG_DIR)
            if (dirv & MASK) != MASK:
                self._idx_write(REG_DIR, dirv | MASK)
            out = self._idx_read(REG_OUT)
            self._idx_write(REG_OUT, (out & ~MASK) | (bits & MASK))
        finally:
            self._exit()

    def set_level(self, name):
        self.set_bits(LEVEL_BITS[name])

    def get_level(self):
        return BITS_LEVEL.get(self.get_bits(), 'custom')
