#!/usr/bin/env python3
"""Offline test of the power-button shutdown prompt state machine (fake hw)."""
import os, sys, threading, time, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcd_ui

tmp = tempfile.mkdtemp(prefix='lcdtest_')
lcd_ui.STATE_FILE = os.path.join(tmp, 'display_state')
lcd_ui.SETTINGS_FILE = os.path.join(tmp, 'settings.json')
lcd_ui.boot_ready = lambda: True
lcd_ui.SHUTDOWN_PROMPT_SECONDS = 1.2

T0 = time.time()
log = []
images = []

class FakeBackend:
    def open(self): pass
    def init_display(self): pass
    def close(self): pass
    def write_image(self, im):
        images.append((round(time.time() - T0, 2), im.copy()))
        if getattr(self, 'stop_at', None) and time.time() - T0 > self.stop_at:
            raise KeyboardInterrupt

class FakeBacklight:
    def open(self): pass
    def close(self): pass
    def set_level(self, name):
        log.append((round(time.time() - T0, 2), 'bl', name))

class FakeButtons:
    LONG_PRESS = 1.0
    long_sent = {'select': False, 'scroll': False}
    def open(self): pass
    def close(self): pass
    def poll(self):
        t = time.time() - T0
        out = []
        if 2.85 <= t < 3.0:
            out.append('scroll_down')
        return out

class FakePowerKey:
    def __init__(self):
        self.grabbed = ['/dev/input/event0']
    def open(self): pass
    def close(self): log.append((round(time.time() - T0, 2), 'pk_close'))
    def poll(self):
        t = time.time() - T0
        out = []
        if 0.3 <= t < 0.45:
            out.append('power_down')
        if 1.7 <= t < 1.85:
            out.append('power_down')
        return out

started = []
class FakePopen:
    def __init__(self, args, **kw):
        started.append((round(time.time() - T0, 2), args))
        log.append((round(time.time() - T0, 2), 'popen', args))

lcd_ui.PortBackend = FakeBackend
lcd_ui.Backlight = FakeBacklight
lcd_ui.GpioButtons = FakeButtons
lcd_ui.PowerKey = FakePowerKey
lcd_ui.subprocess = type('S', (), {'Popen': FakePopen, 'DEVNULL': None, 'run': staticmethod(lcd_ui.subprocess.run)})
lcd_ui.signal = type('Sig', (), {'SIGTERM': 15, 'SIGINT': 2, 'signal': staticmethod(lambda *a: None)})

# simple marker screens
def mk(name):
    def f(backend, *a):
        images.append((round(time.time() - T0, 2), name))
    return f
lcd_ui.SCREENS = [mk('home')]
lcd_ui.screen_settings = mk('settings')
lcd_ui.screen_clock = mk('clock')
lcd_ui.screen_splash = mk('splash')

# capture prompt/power screens as markers
orig_prompt = lcd_ui.screen_shutdown_prompt
def prompt_mark(backend, remaining):
    log.append((round(time.time() - T0, 2), 'prompt', int(remaining)))
    images.append((round(time.time() - T0, 2), 'prompt%d' % int(remaining)))
lcd_ui.screen_shutdown_prompt = prompt_mark
def power_mark(backend, kind):
    log.append((round(time.time() - T0, 2), 'power_screen', kind))
    images.append((round(time.time() - T0, 2), 'power_' + kind))
lcd_ui.screen_power = power_mark

# timeline: t=0.3 power -> prompt; timeout at 1.5 -> cancel; t=1.7 power -> prompt;
# t=2.85 scroll_down -> confirm -> synopoweroff + shutting down screen; stop at 3.3
def run():
    b = FakeBackend()
    def factory():
        b.stop_at = 3.3
        return b
    lcd_ui.PortBackend = factory
    try:
        lcd_ui.main()
    except KeyboardInterrupt:
        pass

th = threading.Thread(target=run, daemon=True)
th.start()
th.join(timeout=8)
print('--- log ---')
for x in log: print(x)
print('--- images ---')
for x in images: print(x)
ok = True
def has(seq):
    return any(x[1:] == seq for x in log)
# assertions
assert has(('prompt', 1)), 'prompt not drawn'
assert has(('power_screen', 'shutdown')), 'shutting down screen missing'
assert any(s[1] == ['/usr/syno/sbin/synopoweroff'] for s in started), 'synopoweroff not called'
prompts = [x for x in log if x[1] == 'prompt']
# prompt opened twice (0.3s and 1.7s)
print('prompt draws:', len(prompts))
assert len(started) == 1, 'synopoweroff called %d times' % len(started)
print('ALL OK')
