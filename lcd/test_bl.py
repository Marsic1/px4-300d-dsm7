#!/usr/bin/env python3
"""Local test: brightness cycle order, auto time-of-day, state persistence, popup rendering."""
import os
import sys
import tempfile
import time

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcd_ui

# --- brightness cycle: high -> medium -> low -> auto -> high (never off) ---
assert lcd_ui.next_level('high') == 'medium'
assert lcd_ui.next_level('medium') == 'low'
assert lcd_ui.next_level('low') == 'auto'
assert lcd_ui.next_level('auto') == 'high'
assert lcd_ui.next_level('off') == 'high'


def at(hour):
    return time.mktime((2026, 12, 29, hour, 30, 0, 0, 0, -1))


# --- auto time-of-day mapping ---
for h in (22, 23, 0, 3, 6):
    assert lcd_ui.auto_level(at(h)) == 'low', h
for h in (7, 8, 9, 17, 18, 21):
    assert lcd_ui.auto_level(at(h)) == 'medium', h
for h in (10, 12, 15, 16):
    assert lcd_ui.auto_level(at(h)) == 'high', h
assert lcd_ui.effective_level('auto', at(23)) == 'low'
assert lcd_ui.effective_level('high', at(23)) == 'high'
assert lcd_ui.effective_level('off', at(12)) == 'off'

# --- state persistence (mode + last_on, auto included) ---
p = os.path.join(tempfile.gettempdir(), 'bl_state_test.txt')
lcd_ui.STATE_FILE = p
if os.path.exists(p):
    os.remove(p)
assert lcd_ui.load_backlight_state() == ('high', 'high')
lcd_ui.save_backlight_state('low', 'low')
assert lcd_ui.load_backlight_state() == ('low', 'low')
lcd_ui.save_backlight_state('auto', 'auto')
assert lcd_ui.load_backlight_state() == ('auto', 'auto')
lcd_ui.save_backlight_state('off', 'auto')
assert lcd_ui.load_backlight_state() == ('off', 'auto')
with open(p, 'w') as f:
    f.write('on\n')
assert lcd_ui.load_backlight_state() == ('high', 'high')
with open(p, 'w') as f:
    f.write('off\n')
assert lcd_ui.load_backlight_state() == ('off', 'high')
os.remove(p)

# --- popup render over home screen ---
lcd_ui.get_local_ip = lambda: '192.168.1.10'
lcd_ui.cpu_usage = lambda: 31.0
lcd_ui.memory_usage = lambda: 27.0
lcd_ui.get_cpu_temp = lambda: 42.0
lcd_ui.get_uptime_str = lambda: '2h 15m'

outdir = os.path.join(HERE, 'preview')
cases = [('high', None), ('medium', None), ('low', None),
         ('auto', at(12)), ('auto', at(8)), ('auto', at(23))]
for i, (mode, now) in enumerate(cases):
    name = 'popup_' + (mode if now is None else 'auto_' + lcd_ui.auto_level(now))

    class Cap:
        def __init__(self, n):
            self.n = n

        def write_image(self, im):
            big = im.resize((im.width * 3, im.height * 3), Image.NEAREST)
            big.save(os.path.join(outdir, self.n + '.png'))

    cap = Cap(name)
    lcd_ui.screen_home(cap, 0, 4)
    lcd_ui.show_backlight_popup(cap, mode, now)
    print('rendered', name)

print('ALL OK')

# --- md sync parser ---
sample = """Personalities : [raid1] [raid5]
md2 : active raid5 sata1p3[0] sata3p3[2] sata2p3[3]
      5850889088 blocks super 1.2 level 5, 64k chunk, algorithm 2 [3/3] [UUU]
      [==>..................]  resync = 12.3% (123456/1000000) finish=10.0min speed=12345K/sec

md0 : active raid1 sata1p1[0] sata3p1[2] sata2p1[1]
      2489216 blocks super 1.2 [26/3] [UUU_______________________]

unused devices: <none>
"""
orig_read = lcd_ui.read_file
lcd_ui.read_file = lambda path, default='': sample if path == '/proc/mdstat' else orig_read(path, default)
assert lcd_ui.get_md_sync() == ('md2', 12.3), lcd_ui.get_md_sync()
lcd_ui.read_file = lambda path, default='': sample.split('md0')[0].split('md2')[0] if path == '/proc/mdstat' else orig_read(path, default)
assert lcd_ui.get_md_sync() is None
lcd_ui.read_file = orig_read

# --- splash / power screen previews ---
for name, fn in (('splash', lambda c: lcd_ui.screen_splash(c)),
                 ('power_shutdown', lambda c: lcd_ui.screen_power(c, 'shutdown')),
                 ('power_reboot', lambda c: lcd_ui.screen_power(c, 'reboot'))):
    class Cap2:
        def __init__(self, n):
            self.n = n

        def write_image(self, im):
            big = im.resize((im.width * 3, im.height * 3), Image.NEAREST)
            big.save(os.path.join(outdir, self.n + '.png'))

    fn(Cap2(name))
    print('rendered', name)

print('SCREENS OK')

# --- power action detection ---
class FakeRes:
    def __init__(self, out):
        self.stdout = out


orig_run = lcd_ui.subprocess.run
lcd_ui.subprocess.run = lambda *a, **k: FakeRes(b'1234 reboot.target start running\n')
assert lcd_ui.detect_power_action() == 'reboot'
lcd_ui.subprocess.run = lambda *a, **k: FakeRes(b'1234 poweroff.target start running\n')
assert lcd_ui.detect_power_action() == 'shutdown'
lcd_ui.subprocess.run = lambda *a, **k: FakeRes(b'1234 px4-lcd.service restart running\n')
assert lcd_ui.detect_power_action() is None
lcd_ui.subprocess.run = orig_run
print('POWER OK')

# --- settings load / save / cycle ---
sp = os.path.join(tempfile.gettempdir(), 'settings_test.json')
orig_settings_file = lcd_ui.SETTINGS_FILE
lcd_ui.SETTINGS_FILE = sp
if os.path.exists(sp):
    os.remove(sp)
s = lcd_ui.load_settings()
assert s == lcd_ui.DEFAULT_SETTINGS, s
assert lcd_ui.cycle_setting(0) == 60  # dim 1m
assert lcd_ui.cycle_setting(0) == 120
assert lcd_ui.cycle_setting(1) == 300  # off 5m
assert lcd_ui.cycle_setting(2) == 5    # rotate 5s
assert lcd_ui.cycle_setting(3) is True  # night clock on
lcd_ui.save_settings()
s2 = lcd_ui.load_settings()
assert s2 == {'dim_after': 120, 'off_after': 300, 'rotate': 5, 'night_clock': True}, s2
# invalid values sanitize to defaults
with open(sp, 'w') as f:
    f.write('{"dim_after": 999, "off_after": "x", "rotate": 7, "night_clock": 1}')
s3 = lcd_ui.load_settings()
assert s3 == {'dim_after': 0, 'off_after': 0, 'rotate': 0, 'night_clock': True}, s3
os.remove(sp)
lcd_ui.SETTINGS_FILE = orig_settings_file
lcd_ui.SETTINGS = dict(lcd_ui.DEFAULT_SETTINGS)
print('SETTINGS OK')

# --- smart temperature parse ---
line = '194 Temperature_Celsius     0x0002   130   130   000    Old_age   Always       -       46 (Min/Max 19/58)'
assert lcd_ui._smart_temp(line) == 46, lcd_ui._smart_temp(line)
line2 = '190 Airflow_Temperature_Cel 0x0022   064   048   045    Old_age   Always   In_the_past 36 (Min/Max 19/45 #12)'
assert lcd_ui._smart_temp(line2) == 36
assert lcd_ui._smart_temp('no temp here') is None
print('SMART OK')

# --- disk health parse (WHEN_FAILED header must not trigger FAIL) ---
fake_out = """=== START OF READ SMART DATA SECTION ===
SMART overall-health self-assessment test result: PASSED
ID# ATTRIBUTE_NAME  FLAG VALUE WORST THRESH TYPE UPDATED WHEN_FAILED RAW_VALUE
194 Temperature_Celsius 0x0002 130 130 000 Old_age Always - 46 (Min/Max 19/58)
"""
orig_exists, orig_cmd = lcd_ui.os.path.exists, lcd_ui._run_cmd
lcd_ui.os.path.exists = lambda p: True
lcd_ui._run_cmd = lambda *a, **k: fake_out
dk = lcd_ui._disk_one('sata1')
assert dk == {'name': 'sata1', 'present': True, 'temp': 46, 'health': 'OK'}, dk
lcd_ui._run_cmd = lambda *a, **k: 'SMART overall-health self-assessment test result: FAILED!\n194 Temperature_Celsius 0x0002 130 130 000 Old_age Always - 41 (Min/Max 19/58)\n'
assert lcd_ui._disk_one('sata1')['health'] == 'FAIL'
lcd_ui._run_cmd = lambda *a, **k: 'Device is in STANDBY mode, exit(2)\n'
dk = lcd_ui._disk_one('sata1')
assert dk['health'] == 'STBY' and dk['temp'] is None, dk
lcd_ui.os.path.exists, lcd_ui._run_cmd = orig_exists, orig_cmd
print('DISK PARSE OK')

# --- alert priority ---
orig = (lcd_ui.get_md_status, lcd_ui.get_cpu_temp, lcd_ui._disk_info)
lcd_ui.get_md_status = lambda dev: 'U_U' if dev == 'md2' else 'UUU'
lcd_ui.get_cpu_temp = lambda: 50.0
lcd_ui._disk_info = lambda mp: (95.0, 10.0, 100.0)
assert lcd_ui.get_alert() == 'RAID md2 DEGRADED', lcd_ui.get_alert()
lcd_ui.get_md_status = lambda dev: 'UUU'
assert lcd_ui.get_alert() == 'VOLUME 95% FULL', lcd_ui.get_alert()
lcd_ui._disk_info = lambda mp: (50.0, 10.0, 100.0)
lcd_ui.get_cpu_temp = lambda: 85.0
assert lcd_ui.get_alert() == 'CPU HOT 85\u00b0C', lcd_ui.get_alert()
lcd_ui.get_cpu_temp = lambda: 42.0
assert lcd_ui.get_alert() is None
lcd_ui.get_md_status, lcd_ui.get_cpu_temp, lcd_ui._disk_info = orig
print('ALERT OK')


# --- both-buttons chord detection ---
class FakeBtn(lcd_ui.GpioButtons):
    def __init__(self, seq):
        super().__init__()
        self.seq = list(seq)

    def read_buttons(self):
        return self.seq.pop(0)


b = FakeBtn([(False, False), (True, False), (True, True), (False, True),
             (False, False), (False, False), (True, False), (False, False)])
assert b.poll() == []                  # first poll syncs state
assert b.poll() == ['select_down']     # first button down
assert b.poll() == ['both_down']       # second pressed while first held -> chord
assert b.poll() == []                  # one released, still chord
assert b.poll() == []                  # both released -> no up events
assert b.poll() == []                  # idle
assert b.poll() == ['select_down']     # normal press works again after chord
assert b.poll() == ['select_up']
print('CHORD OK')
