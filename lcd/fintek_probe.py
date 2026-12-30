#!/usr/bin/env python3
"""Read-only probe of the Fintek F7188x Super-I/O GPIO block (bank 30 = GPIO30-37) via /dev/port.
Mirrors gpio-f7188x.c: config port 0x2e/0x4e, unlock 0x87 x2, LD 0x06 (GPIO), lock 0xaa."""
import os

fd = os.open('/dev/port', os.O_RDWR)


def inb(p):
    return os.pread(fd, 1, p)[0]


def outb(p, v):
    os.pwrite(fd, bytes([v]), p)


def inw(base, reg):
    outb(base, reg)
    hi = inb(base + 1)
    outb(base, reg + 1)
    lo = inb(base + 1)
    return (hi << 8) | lo


def outb_idx(base, reg, val):
    outb(base, reg)
    outb(base + 1, val)


def inb_idx(base, reg):
    outb(base, reg)
    return inb(base + 1)


for base in (0x2E, 0x4E):
    outb(base, 0x87)
    outb(base, 0x87)
    manid = inw(base, 0x23)
    devid = inw(base, 0x20)
    devrev = inb_idx(base, 0x22)
    print('base 0x%02x: manid=0x%04x devid=0x%04x rev=%d' % (base, manid, devid, devrev))
    if manid == 0x1934:
        outb_idx(base, 0x07, 0x06)  # LD 6 = GPIO
        for bank, rb in (('GPIO0-7', 0xF0), ('GPIO10-17', 0xE0), ('GPIO20-27', 0xD0),
                         ('GPIO30-37', 0xC0), ('GPIO40-47', 0xB0), ('GPIO50-57', 0xA0),
                         ('GPIO60-67', 0x90), ('GPIO70-77', 0x80)):
            d = inb_idx(base, rb)
            do = inb_idx(base, rb + 1)
            di = inb_idx(base, rb + 2)
            m = inb_idx(base, rb + 3)
            print('  %-10s @0x%02x dir=0x%02x out=0x%02x in=0x%02x mode=0x%02x' % (bank, rb, d, do, di, m))
        # pin function select regs often used by Fintek (0x28..0x2b)
        print('  pinmux 0x28-0x2b:', ['0x%02x' % inb_idx(base, r) for r in (0x28, 0x29, 0x2A, 0x2B)])
    outb(base, 0xAA)
os.close(fd)
