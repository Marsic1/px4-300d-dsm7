#!/usr/bin/env python3
"""Pure-userspace ST7565R LCD backend for the Iomega/Lenovo PX4-300D.

Same hardware access as ums8485md.ko, but done from userspace through /dev/port
(no kernel module, no compile, survives DSM updates):
  - ICH9 LPC bridge (00:1f.0) GPIOBASE read from PCI config offset 0x48
  - pins: SI=6, SCL=7, RS=16, A0=19, CS1=21 on GP_LVL (GPIOBASE+0x0C)
Requires root (for /dev/port and the PCI config read).
"""

import os
import struct
import time

LCD_WIDTH = 128
LCD_HEIGHT = 64
LCD_PAGES = 8

WIX_LCM_CMD_PON = 0x01
WIX_LCM_CMD_POFF = 0x02
WIX_LCM_CMD_RESET = 0x03
WIX_LCM_CMD_DISP_NORMAL = 0x04
WIX_LCM_CMD_WRITE_DATA = 0x0c


class PortBackend:
    LPC_CONFIG = '/sys/bus/pci/devices/0000:00:1f.0/config'
    OFF_USE_SEL = 0x000
    OFF_IO_SEL = 0x004
    OFF_GP_LVL = 0x00C
    BIT_SI = 1 << 6
    BIT_SCL = 1 << 7
    BIT_RS = 1 << 16
    BIT_A0 = 1 << 19
    BIT_CS1 = 1 << 21
    ALL = BIT_SI | BIT_SCL | BIT_RS | BIT_A0 | BIT_CS1
    INIT = [0xa0, 0x2f, 0xa2, 0xc8, 0x27, 0x81, 0x17, 0xaf]

    def __init__(self):
        self.fd = None
        self.base = None
        self.lvl = 0

    # --- low level port io ---
    def _inl(self, off):
        return struct.unpack('<I', os.pread(self.fd, 4, self.base + off))[0]

    def _outl(self, val, off):
        os.pwrite(self.fd, struct.pack('<I', val & 0xFFFFFFFF), self.base + off)

    def _set(self, mask, value):
        if value:
            self.lvl |= mask
        else:
            self.lvl &= ~mask
        self._outl(self.lvl, self.OFF_GP_LVL)

    def _write_byte(self, is_data, data):
        self._set(self.BIT_CS1, 0)
        self._set(self.BIT_A0, 1 if is_data else 0)
        for _ in range(8):
            self._set(self.BIT_SCL, 0)
            self._set(self.BIT_SI, 1 if (data & 0x80) else 0)
            self._set(self.BIT_SCL, 1)
            data = (data << 1) & 0xFF
        self._set(self.BIT_CS1, 1)

    def _cmd(self, b):
        self._write_byte(0, b)

    def _data(self, b):
        self._write_byte(1, b)

    # --- backend interface used by lcd.py ---
    def open(self):
        with open(self.LPC_CONFIG, 'rb') as f:
            f.seek(0x48)
            cfg = struct.unpack('<I', f.read(4))[0]
        self.base = cfg & 0xFFC0
        if not self.base:
            raise OSError('ICH9 GPIOBASE not configured')
        self.fd = os.open('/dev/port', os.O_RDWR)
        use_sel = self._inl(self.OFF_USE_SEL)
        self._outl(use_sel | self.ALL, self.OFF_USE_SEL)
        io_sel = self._inl(self.OFF_IO_SEL)
        self._outl(io_sel & ~self.ALL, self.OFF_IO_SEL)
        # all LCD pins low, then RS reset pulse (same as the kernel driver)
        self.lvl = self._inl(self.OFF_GP_LVL) & self.ALL
        self._set(self.ALL, 0)
        time.sleep(0.2)
        self._set(self.BIT_RS, 1)
        time.sleep(0.2)
        self._set(self.BIT_CS1, 1)
        self._set(self.BIT_SCL, 1)
        for b in self.INIT:
            self._cmd(b)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def init_display(self):
        for b in self.INIT:
            self._cmd(b)
        self._cmd(0xaf)  # display on
        self._cmd(0xa6)  # normal (not inverted)
        self.clear()

    def clear(self):
        for page in range(LCD_PAGES):
            self._cmd(0xb0 + page)
            self._cmd(0x00)
            self._cmd(0x10)
            for _ in range(LCD_WIDTH):
                self._data(0)

    def write_image(self, pil_image):
        pixels = pil_image.convert('L').load()
        for page in range(LCD_PAGES):
            self._cmd(0xb0 + page)
            self._cmd(0x00)
            self._cmd(0x10)
            for col in range(LCD_WIDTH):
                val = 0
                for bit in range(8):
                    row = page * 8 + bit
                    if row < LCD_HEIGHT and pixels[col, row] != 0:
                        val |= (1 << bit)
                self._data(val)

    def write_pattern(self, kind='checker'):
        """Quick raw test pattern without PIL."""
        for page in range(LCD_PAGES):
            self._cmd(0xb0 + page)
            self._cmd(0x00)
            self._cmd(0x10)
            for col in range(LCD_WIDTH):
                if kind == 'checker':
                    v = 0x55 if ((col // 8 + page) % 2 == 0) else 0xAA
                elif kind == 'stripes':
                    v = 0xFF if (col // 4) % 2 == 0 else 0x00
                else:
                    v = 0x00
                self._data(v)
