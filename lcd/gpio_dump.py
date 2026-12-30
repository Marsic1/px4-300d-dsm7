#!/usr/bin/env python3
"""Dump ICH9 GPIO register banks (read-only) to look for a backlight pin."""
import os
import struct

fd = os.open('/dev/port', os.O_RDONLY)
base = 0x480
names = {
    0x00: 'USE_SEL', 0x04: 'IO_SEL', 0x0C: 'GP_LVL',
    0x30: 'USE_SEL2', 0x34: 'IO_SEL2', 0x38: 'GP_LVL2',
}
for off in sorted(names):
    v = struct.unpack('<I', os.pread(fd, 4, base + off))[0]
    print('%-9s 0x%02x = 0x%08x  bits: %s' % (
        names[off], off, v, ' '.join(str(b) for b in range(32) if v & (1 << b)) or '-'))
os.close(fd)
