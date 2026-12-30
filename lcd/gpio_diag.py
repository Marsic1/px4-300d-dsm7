#!/usr/bin/env python3
"""Read ICH9 GPIO state: buttons (bits 4/5) and LCD pin config, plus backlight PWM presence."""
import os, struct, glob, sys

fd = os.open('/dev/port', os.O_RDONLY)
base = 0x480
def r(off):
    return struct.unpack('<I', os.pread(fd, 4, base + off))[0]
print('USE_SEL  0x%08x' % r(0x000))
print('IO_SEL   0x%08x' % r(0x004))
print('GP_LVL   0x%08x' % r(0x00C))
lvl = r(0x00C)
print('buttons: select(bit4)=%d scroll(bit5)=%d  (1 = not pressed)' % ((lvl >> 4) & 1, (lvl >> 5) & 1))
os.close(fd)
print('hwmon:', sorted(glob.glob('/sys/class/hwmon/hwmon*')))
for p in sorted(glob.glob('/sys/class/hwmon/hwmon*')):
    try:
        name = open(os.path.join(p, 'name')).read().strip()
    except Exception:
        name = '?'
    files = [os.path.basename(f) for f in glob.glob(os.path.join(p, '*')) if os.path.isfile(f)]
    print(' ', p, name, [f for f in files if 'pwm' in f or 'temp' in f or 'fan' in f][:10])
print('i2c:', sorted(glob.glob('/sys/class/i2c-adapter/i2c-*')))
