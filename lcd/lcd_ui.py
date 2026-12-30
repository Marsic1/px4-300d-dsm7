#!/usr/bin/env python3
"""PX4-300D front LCD UI (128x64 ST7565R) - userspace ICH9 GPIO backend, no kernel module.

Screens: Home, Storage, Network, System, Disks.
Buttons: SELECT (lower, GPIO4) = next screen, SCROLL (upper, GPIO5) = previous screen.
Press both buttons together = settings overlay (SELECT = next row, SCROLL = change value, both = close).
Long-press lower button = cycle backlight high -> medium -> low -> auto -> high (Fintek F71808E GPIO30-32).
  auto = time of day: high 10:00-17:00, medium 07:00-10:00 and 17:00-22:00, low 22:00-07:00.
Long-press upper button = backlight off/on (on restores last lit mode, including auto).
A short popup shows the brightness setting whenever it changes.
Power button (ACPI KEY_POWER, evdev devices grabbed so acpid/logind ignore the key):
  opens a "SHUTDOWN?" prompt; pressing the upper (top) button confirms and runs
  /usr/syno/sbin/synopoweroff; no press within SHUTDOWN_PROMPT_SECONDS (or pressing
  the power button again) cancels and returns to the previous screen.
Settings (JSON /usr/local/lcd/settings.json): dim_after / off_after (inactivity), rotate (auto screen
rotation seconds), night_clock (big clock at night in auto mode).
Boot splash on start; on SIGTERM shows REBOOTING / SHUTTING DOWN (systemd target).
Storage shows md sync progress; alert banner on RAID degraded / volume full / CPU hot.
State persisted in /usr/local/lcd/display_state as "<mode> <last_on>".
"""
try:
    import fcntl
except ImportError:  # non-Linux (offline preview harness)
    fcntl = None
import glob
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import time

sys.path.insert(0, '/usr/local/lcd')
from port_backend import PortBackend
from px4_backlight import Backlight

from PIL import Image, ImageDraw, ImageFont

LCD_WIDTH = 128
LCD_HEIGHT = 64

ICH9_GPIOBASE = 0x0480
ICH9_GP_LVL_OFF = 0x00C
BTN_SELECT_BIT = 1 << 4
BTN_SCROLL_BIT = 1 << 5


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


F_TITLE = _font(10)
F_LABEL = _font(9)
F_BODY = _font(10)
F_IP = _font(11)
F_IP_BIG = _font(12)
F_SPEED = _font(18)
F_HERO = _font(26)


class GpioButtons:
    LONG_PRESS = 1.0  # seconds held before a long-press fires

    def __init__(self):
        self.fd = None
        self.prev_select = None  # None until the first poll syncs the real state
        self.prev_scroll = None
        self.pressed_at = {'select': None, 'scroll': None}
        self.long_sent = {'select': False, 'scroll': False}
        self.chord = False  # both buttons held: swallow until fully released

    def open(self):
        self.fd = os.open('/dev/port', os.O_RDONLY)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def read_buttons(self):
        lvl = struct.unpack('<I', os.pread(self.fd, 4, ICH9_GPIOBASE + ICH9_GP_LVL_OFF))[0]
        return (not bool(lvl & BTN_SELECT_BIT), not bool(lvl & BTN_SCROLL_BIT))

    def poll(self):
        """Events: <name>_down / <name>_up on edges, <name>_long once when held >= LONG_PRESS,
        both_down when both buttons are held together."""
        sel, scr = self.read_buttons()
        now = time.time()
        events = []
        if self.prev_select is None:
            # first poll: sync to the real state, emit no edges (a button may already be held)
            self.prev_select, self.prev_scroll = sel, scr
            if sel:
                self.pressed_at['select'] = now
            if scr:
                self.pressed_at['scroll'] = now
            return events
        if self.chord:
            self.prev_select, self.prev_scroll = sel, scr
            if not sel and not scr:
                self.chord = False
            return events
        if sel and scr:
            # both buttons together: one chord event, swallow this press
            self.chord = True
            self.pressed_at['select'] = None
            self.pressed_at['scroll'] = None
            self.long_sent['select'] = True
            self.long_sent['scroll'] = True
            self.prev_select, self.prev_scroll = sel, scr
            events.append('both_down')
            return events
        for name, pressed, prev in (('select', sel, self.prev_select),
                                    ('scroll', scr, self.prev_scroll)):
            if pressed and not prev:
                events.append(name + '_down')
                self.pressed_at[name] = now
                self.long_sent[name] = False
            elif pressed and prev:
                if (not self.long_sent[name]
                        and self.pressed_at[name] is not None
                        and now - self.pressed_at[name] >= self.LONG_PRESS):
                    events.append(name + '_long')
                    self.long_sent[name] = True
            elif not pressed and prev:
                events.append(name + '_up')
                self.pressed_at[name] = None
        self.prev_select = sel
        self.prev_scroll = scr
        return events


class PowerKey:
    """ACPI power button (KEY_POWER) read straight from evdev.

    The event devices are grabbed with EVIOCGRAB so acpid (/etc/acpi/events/power ->
    synopoweroff) and systemd-logind never see the key and cannot shut the NAS down
    without the on-screen confirmation.  The grab is released automatically when the
    process dies, so a dead UI falls back to the stock behaviour.
    """
    EV_KEY = 1
    KEY_POWER = 116
    EVIOCGRAB = 0x40044590  # _IOW('E', 0x90, int)
    EVENT_FMT = 'llHHi'     # struct input_event (64-bit timeval)
    EVENT_SIZE = struct.calcsize(EVENT_FMT)

    def __init__(self):
        self.fds = []
        self.grabbed = []
        self.next_scan = 0.0

    def _find(self):
        found = []
        for ev in sorted(glob.glob('/sys/class/input/event*')):
            name = read_file(os.path.join(ev, 'device/name')).strip().lower()
            has_power = False
            caps = read_file(os.path.join(ev, 'device/capabilities/key')).split()
            if caps:
                try:
                    idx = len(caps) - 1 - (self.KEY_POWER // 64)
                    if 0 <= idx < len(caps):
                        has_power = bool(int(caps[idx], 16) & (1 << (self.KEY_POWER % 64)))
                except ValueError:
                    has_power = False
            if 'power button' in name or has_power:
                found.append('/dev/input/' + os.path.basename(ev))
        return found

    def open(self):
        newly = []
        for path in self._find():
            if path in self.grabbed:
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            try:
                if fcntl is not None:
                    fcntl.ioctl(fd, self.EVIOCGRAB, 1)
                    self.grabbed.append(path)
                    newly.append(path)
            except OSError as e:
                print(f'power key grab failed on {path}: {e}')
            self.fds.append(fd)
        if newly:
            print('power key grabbed: ' + ', '.join(newly))

    def close(self):
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass
        self.fds = []
        self.grabbed = []

    def poll(self):
        """Return 'power_down' / 'power_up' for KEY_POWER press/release."""
        events = []
        now = time.time()
        if not self.fds and now >= self.next_scan:
            self.next_scan = now + 5.0
            self.open()
        for fd in list(self.fds):
            while True:
                try:
                    data = os.read(fd, self.EVENT_SIZE * 16)
                except BlockingIOError:
                    break
                except OSError:
                    # device vanished (button module reloaded): rescan soon
                    self.fds.remove(fd)
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    self.next_scan = 0.0
                    break
                if not data:
                    break
                for i in range(0, len(data) - self.EVENT_SIZE + 1, self.EVENT_SIZE):
                    _, _, etype, code, value = struct.unpack_from(self.EVENT_FMT, data, i)
                    if etype == self.EV_KEY and code == self.KEY_POWER:
                        if value == 1:
                            events.append('power_down')
                        elif value == 0:
                            events.append('power_up')
        return events


# ---------- system info helpers ----------

def read_file(path, default=''):
    try:
        with open(path, 'r') as f:
            return f.read()
    except Exception:
        return default


def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('192.255.255.255', 1))
        return s.getsockname()[0]
    except Exception:
        return '127.0.0.1'
    finally:
        s.close()


def get_hostname():
    try:
        return socket.gethostname()
    except Exception:
        return 'px4'


def get_load_avg():
    parts = read_file('/proc/loadavg').split()[:3]
    try:
        return [float(x) for x in parts]
    except Exception:
        return [0.0, 0.0, 0.0]


def get_cpu_count():
    txt = read_file('/proc/cpuinfo')
    return max(txt.count('processor\t:'), 1)


_cpu_prev = {'t': 0.0, 'total': 0, 'idle': 0}


def _cpu_times():
    """Return (total, idle) jiffies from /proc/stat (idle includes iowait)."""
    try:
        parts = read_file('/proc/stat').splitlines()[0].split()
        vals = [int(x) for x in parts[1:9]]  # user nice system idle iowait irq softirq steal
        return sum(vals), vals[3] + vals[4]
    except Exception:
        return 0, 0


def cpu_usage(sample=0.35):
    """Real CPU utilisation from /proc/stat deltas: busy = total - idle - iowait.

    Unlike loadavg / ncpu this is the same metric DSM Resource Monitor reports.
    Between refreshes the delta spans the whole gap, so the number is an average.
    """
    total, idle = _cpu_times()
    now = time.time()
    p = _cpu_prev
    if p['t'] == 0 or now - p['t'] > 15:
        t0, i0 = total, idle
        time.sleep(sample)
        total, idle = _cpu_times()
        now = time.time()
        dt, di = total - t0, idle - i0
        p.update(t=now, total=total, idle=idle)
    else:
        dt, di = total - p['total'], idle - p['idle']
        p.update(t=now, total=total, idle=idle)
    if dt <= 0:
        return 0.0
    return max(0.0, min(100.0, (1.0 - di / dt) * 100.0))


def meminfo():
    out = {}
    for line in read_file('/proc/meminfo').splitlines():
        parts = line.split()
        if len(parts) >= 2:
            try:
                out[parts[0].rstrip(':')] = int(parts[1])
            except ValueError:
                pass
    return out


def memory_usage():
    m = meminfo()
    try:
        total = m['MemTotal']
        used = total - (m.get('MemFree', 0) + m.get('Buffers', 0) + m.get('Cached', 0))
        return used / total * 100.0
    except Exception:
        return 0.0


def get_cpu_temp():
    for path in sorted(glob.glob('/sys/class/hwmon/hwmon*')):
        try:
            if read_file(os.path.join(path, 'name')).strip() != 'coretemp':
                continue
            for f in ('temp1_input', 'temp2_input', 'temp3_input', 'temp4_input'):
                v = read_file(os.path.join(path, f)).strip()
                if v and v != '0':
                    return int(v) / 1000.0
        except Exception:
            continue
    return 0.0


def get_uptime_str():
    txt = read_file('/proc/uptime').split()
    try:
        secs = int(float(txt[0]))
    except Exception:
        return '?'
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f'{d}d {h}h'
    if h:
        return f'{h}h {m}m'
    return f'{m}m'


def get_md_status(dev):
    try:
        for block in read_file('/proc/mdstat').split('\n\n'):
            if dev in block:
                for line in block.splitlines():
                    s = ''.join(c for c in line if c in 'U_')
                    if s:
                        return s
    except Exception:
        pass
    return 'N/A'


def _md_text(s):
    """mdstat flags ('UUU') -> plain word."""
    if not s or s == 'N/A':
        return 'N/A'
    return 'OK' if set(s) <= {'U'} else 'DEGRADED'


def get_md_sync():
    """Return (dev, pct) for an active resync/recovery/check/reshape, else None."""
    cur = None
    for line in read_file('/proc/mdstat').splitlines():
        if line.startswith('md') and ':' in line:
            cur = line.split()[0]
            continue
        if '%' not in line or '=' not in line:
            continue
        low = line.lower()
        if not any(k in low for k in ('resync', 'recovery', 'check', 'reshape')):
            continue
        m = re.search(r'=\s*([0-9.]+)\s*%', line)
        if not m:
            continue
        try:
            pct = float(m.group(1))
        except ValueError:
            continue
        if cur:
            return cur, pct
    return None


# ---------- extra probes (cached) ----------

_probe_cache = {}


def _cached(key, ttl, fn):
    item = _probe_cache.get(key)
    now = time.time()
    if item is not None and now - item[0] < ttl:
        return item[1]
    try:
        val = fn()
    except Exception:
        val = None
    _probe_cache[key] = (now, val)
    return val


def _run_cmd(args, timeout=3):
    try:
        out = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=timeout).stdout
        if isinstance(out, bytes):
            out = out.decode('utf-8', 'ignore')
        return out
    except Exception:
        return ''


def _smart_temp(out):
    """Parse a SMART temperature attribute line (Temperature_Celsius / Airflow_Temperature)."""
    for line in out.splitlines():
        low = line.lower()
        if 'temperature' not in low and 'airflow' not in low:
            continue
        head = line.split('(', 1)[0]
        for tok in reversed(head.replace('-', ' ').split()):
            if tok.isdigit():
                v = int(tok)
                if 0 < v < 100:
                    return v
                break
    return None


BAYS = ('sata1', 'sata2', 'sata3', 'sata4')


def _disk_one(name):
    dev = '/dev/' + name
    if not os.path.exists(dev):
        return {'name': name, 'present': False, 'temp': None, 'health': '--'}
    out = _run_cmd(['/usr/bin/smartctl', '-n', 'standby', '-H', '-A', dev], timeout=4)
    up = out.upper()
    health = '?'
    if 'STANDBY' in up or 'SLEEP' in up:
        health = 'STBY'
    else:
        health_line = ''
        for line in out.splitlines():
            if 'overall-health' in line.lower():
                health_line = line.upper()
                break
        if 'FAILED' in health_line:
            health = 'FAIL'
        elif 'PASSED' in health_line:
            health = 'OK'
    temp = None if health in ('STBY', '--') else _smart_temp(out)
    return {'name': name, 'present': True, 'temp': temp, 'health': health}


def get_disks():
    return _cached('disks', 60, lambda: [_disk_one(n) for n in BAYS])


def _ups_probe():
    out = _run_cmd(['/usr/bin/upsc', '-l'], timeout=2)
    names = [l.strip() for l in out.splitlines()
             if l.strip() and not l.lower().startswith(('error', 'init'))]
    if not names:
        return None
    out = _run_cmd(['/usr/bin/upsc', names[0]], timeout=2)
    if not out.strip():
        return None
    vals = {}
    for line in out.splitlines():
        if ':' in line:
            k, v = line.split(':', 1)
            vals[k.strip()] = v.strip()
    status = vals.get('ups.status', '')
    try:
        charge = int(float(vals.get('battery.charge', '')))
    except Exception:
        charge = None
    if not status and charge is None:
        return None
    return charge, status


def get_ups():
    return _cached('ups', 60, _ups_probe)


TS_BIN = '/usr/local/tailscale/tailscale'
TS_SOCK = '/run/tailscale/tailscaled.sock'


def _ts_probe():
    if not os.path.exists(TS_BIN):
        return None
    out = _run_cmd([TS_BIN, '--socket=' + TS_SOCK, 'ip', '-4'], timeout=2).strip()
    return out.splitlines()[0].strip() if out else None


def get_ts_ip():
    return _cached('ts', 30, _ts_probe)


def get_alert():
    """Short warning string for the banner, or None."""
    for dev in ('md0', 'md2'):
        if _md_text(get_md_status(dev)) == 'DEGRADED':
            return f'RAID {dev} DEGRADED'
    t = get_cpu_temp()
    if t >= 80:
        return f'CPU HOT {t:.0f}\u00b0C'
    p, _, _ = _disk_info('/volume1')
    if p is not None and p >= 90:
        return f'VOLUME {p:.0f}% FULL'
    return None


def _disk_info(mountpoint):
    """Return (pct, used_gb, total_gb) or (None, 0, 0)."""
    try:
        st = os.statvfs(mountpoint)
        total = st.f_blocks * st.f_frsize
        if not total:
            return None, 0.0, 0.0
        free = st.f_bavail * st.f_frsize
        used = total - free
        return used / total * 100.0, used / 1024 ** 3, total / 1024 ** 3
    except Exception:
        return None, 0.0, 0.0


def mount_exists(mountpoint):
    try:
        return os.path.ismount(mountpoint)
    except Exception:
        return False


def get_dsm_version():
    txt = read_file('/etc/VERSION')
    try:
        vals = dict(line.split('=', 1) for line in txt.splitlines() if '=' in line)
        clean = lambda k: vals.get(k, '').strip('"')
        return f"{clean('productversion')}-{clean('buildnumber')}"
    except Exception:
        return '?'


def get_kernel():
    try:
        return os.uname()[2]
    except Exception:
        return '?'


def _primary_iface():
    """First non-loopback interface that has a live link (carrier=1)."""
    for _, name in socket.if_nameindex():
        if name in ('lo', 'sit0'):
            continue
        try:
            if read_file(f'/sys/class/net/{name}/carrier').strip() == '1':
                return name
        except Exception:
            continue
    return None


def get_mac(iface):
    try:
        return read_file(f'/sys/class/net/{iface}/address').strip().upper()
    except Exception:
        return '?'


def get_link_speed(iface):
    v = read_file(f'/sys/class/net/{iface}/speed').strip()
    try:
        return int(v)
    except Exception:
        return 0


_net_prev = {'t': None, 'rx': 0, 'tx': 0, 'iface': None}


def get_net_rate():
    """Return (iface, rx_kbps, tx_kbps)."""
    iface = _primary_iface()
    if not iface:
        return None, 0.0, 0.0
    if _net_prev['t'] is None or _net_prev['iface'] != iface:
        rx, tx = _read_net_bytes(iface)
        _net_prev.update(t=time.time(), rx=rx, tx=tx, iface=iface)
        time.sleep(0.3)
    rx, tx = _read_net_bytes(iface)
    now = time.time()
    rxk = txk = 0.0
    if now > _net_prev['t']:
        dt = now - _net_prev['t']
        rxk = max(0.0, (rx - _net_prev['rx']) / dt / 1024.0)
        txk = max(0.0, (tx - _net_prev['tx']) / dt / 1024.0)
    _net_prev.update(t=now, rx=rx, tx=tx, iface=iface)
    return iface, rxk, txk


def _read_net_bytes(iface):
    for line in read_file('/proc/net/dev').splitlines():
        if line.strip().startswith(iface + ':'):
            parts = line.split(':', 1)[1].split()
            try:
                return int(parts[0]), int(parts[8])
            except Exception:
                break
    return 0, 0


def _fmt_vol(u_gb, t_gb):
    if t_gb >= 1000:
        return f'{u_gb / 1000:.1f} / {t_gb / 1000:.1f} TB'
    return f'{u_gb:.1f} / {t_gb:.1f} GB'


def _fmt_rate(kbps):
    if kbps >= 1024:
        return f'{kbps / 1024:.1f} MB/s'
    return f'{kbps:.1f} KB/s'


# ---------- drawing helpers ----------

def new_screen():
    im = Image.new('1', (LCD_WIDTH, LCD_HEIGHT), 0)
    return im, ImageDraw.Draw(im)


LAST_IM = None  # last frame pushed to the panel, used as base for the popup overlay


def present(backend, im, alert=True):
    """Push a full screen frame and remember it so the popup can overlay it."""
    global LAST_IM
    if alert:
        msg = get_alert()
        if msg:
            im = im.copy()
            d = ImageDraw.Draw(im)
            d.rounded_rectangle([1, 54, LCD_WIDTH - 2, 63], radius=2, fill=0, outline=1)
            put(d, LCD_WIDTH // 2, 56, msg, F_LABEL, align='c')
    LAST_IM = im.copy()
    backend.write_image(im)


def put(draw, x, y, s, font, fill=1, align='l'):
    """Draw text with its ink box top-left at (x, y); align l/c/r. Returns ink width."""
    bb = draw.textbbox((0, 0), s, font=font)
    w = bb[2] - bb[0]
    if align == 'r':
        x -= w
    elif align == 'c':
        x -= w // 2
    draw.text((x - bb[0], y - bb[1]), s, font=font, fill=fill)
    return w


def header(draw, title, right=''):
    put(draw, 2, 2, title, F_TITLE)
    if right:
        put(draw, LCD_WIDTH - 2, 2, right, F_TITLE, align='r')
    draw.line([2, 12, LCD_WIDTH - 3, 12], fill=1)


def pills(draw, active, count):
    """Page indicator: filled pills bottom-centre, active one wider."""
    gap = 3
    widths = [8 if i == active else 3 for i in range(count)]
    total = sum(widths) + gap * (count - 1)
    x = (LCD_WIDTH - total) // 2
    for w in widths:
        draw.rounded_rectangle([x, 60, x + w - 1, 62], radius=1, fill=1)
        x += w + gap


def seg_bar(draw, x, y, w, h, pct, n=10):
    """Segmented meter: n blocks, filled ones solid, rest outlined."""
    gap = 1
    bw = (w - (n - 1) * gap) // n
    if pct is None:
        filled = 0
    else:
        filled = int(round(max(0.0, min(100.0, pct)) / 100.0 * n))
        if pct > 0 and filled == 0:
            filled = 1
    for i in range(n):
        bx = x + i * (bw + gap)
        if i < filled:
            draw.rectangle([bx, y, bx + bw - 1, y + h - 1], fill=1)
        else:
            draw.rectangle([bx, y, bx + bw - 1, y + h - 1], outline=1)


def pill_bar(draw, x, y, w, h, pct):
    """Rounded progress bar with pill fill."""
    r = h // 2
    draw.rounded_rectangle([x, y, x + w - 1, y + h - 1], radius=r, outline=1)
    if pct is None or pct <= 0:
        return
    inner = w - 2
    fw = int(round(inner * min(100.0, pct) / 100.0))
    fw = max(fw, h - 2)
    draw.rounded_rectangle([x + 1, y + 1, x + fw, y + h - 2], radius=max(1, r - 1), fill=1)


# ---------- screens ----------

def screen_home(backend, idx=0, total=4):
    im, d = new_screen()
    header(d, 'PX4-300D', time.strftime('%H:%M'))
    cpu = cpu_usage()
    ram = memory_usage()
    # left: CPU hero
    put(d, 2, 15, 'CPU', F_LABEL)
    put(d, 2, 24, f'{cpu:.0f}%', F_HERO)
    # right: RAM + uptime
    put(d, 66, 15, 'RAM', F_LABEL)
    put(d, LCD_WIDTH - 2, 15, f'{ram:.0f}%', F_LABEL, align='r')
    seg_bar(d, 66, 25, 60, 6, ram)
    put(d, 66, 36, 'up ' + get_uptime_str(), F_LABEL)
    # bottom row: IP + temp
    put(d, 2, 45, get_local_ip(), F_IP)
    put(d, LCD_WIDTH - 2, 46, f'{get_cpu_temp():.0f}\u00b0C', F_LABEL, align='r')
    pills(d, idx, total)
    present(backend, im)


def screen_storage(backend, idx=1, total=4):
    im, d = new_screen()
    header(d, 'STORAGE', time.strftime('%H:%M'))
    p_root, u_root, t_root = _disk_info('/')
    has_vol = mount_exists('/volume1')
    p_vol, u_vol, t_vol = _disk_info('/volume1') if has_vol else (None, 0.0, 0.0)
    # volume 1 hero bar
    put(d, 2, 15, 'VOLUME 1', F_LABEL)
    if p_vol is not None:
        put(d, LCD_WIDTH - 2, 15, _fmt_vol(u_vol, t_vol), F_LABEL, align='r')
    else:
        put(d, LCD_WIDTH - 2, 15, 'no volume', F_LABEL, align='r')
    pill_bar(d, 2, 25, LCD_WIDTH - 4, 8, p_vol)
    # system partition
    put(d, 2, 39, 'SYS', F_LABEL)
    pill_bar(d, 26, 39, 70, 6, p_root)
    put(d, LCD_WIDTH - 2, 39, f'{p_root:.0f}%' if p_root is not None else '--', F_LABEL, align='r')
    # raid state (shows sync progress while a resync/scrub runs)
    sync = get_md_sync()

    def md_label(dev):
        if sync and sync[0] == dev:
            return f'{dev}: SYNC {sync[1]:.0f}%'
        return dev + ': ' + _md_text(get_md_status(dev))

    put(d, 2, 50, md_label('md0'), F_LABEL)
    put(d, LCD_WIDTH - 2, 50, md_label('md2'), F_LABEL, align='r')
    pills(d, idx, total)
    present(backend, im)


def screen_network(backend, idx=2, total=4):
    im, d = new_screen()
    header(d, 'NETWORK', time.strftime('%H:%M'))
    iface, rxk, txk = get_net_rate()
    if not iface:
        put(d, LCD_WIDTH // 2, 28, 'no interface', F_BODY, align='c')
        pills(d, idx, total)
        present(backend, im)
        return
    speed = get_link_speed(iface)
    if 0 < speed <= 10000:
        w = put(d, 2, 15, str(speed), F_SPEED)
        put(d, 2 + w + 3, 21, 'Mb/s', F_LABEL)
    else:
        put(d, 2, 15, 'link up', F_SPEED)
    put(d, LCD_WIDTH - 2, 15, 'RX ' + _fmt_rate(rxk), F_LABEL, align='r')
    put(d, LCD_WIDTH - 2, 25, 'TX ' + _fmt_rate(txk), F_LABEL, align='r')
    put(d, 2, 35, get_local_ip(), F_IP_BIG)
    ts = get_ts_ip()
    put(d, 2, 48, ('TS ' + ts) if ts else get_mac(iface), F_LABEL)
    put(d, LCD_WIDTH - 2, 48, iface, F_LABEL, align='r')
    pills(d, idx, total)
    present(backend, im)


def screen_system(backend, idx=3, total=6):
    im, d = new_screen()
    header(d, 'SYSTEM', time.strftime('%H:%M'))
    rows = [
        ('DSM', get_dsm_version()),
        ('KERNEL', get_kernel()),
        ('TEMP', f'{get_cpu_temp():.0f}\u00b0C'),
    ]
    ups = get_ups()
    if ups:
        charge, status = ups
        val = (f'{charge}% ' if charge is not None else '') + (status or '')
        rows.append(('UPS', val.strip()))
    iface = _primary_iface()
    rows.append(('MAC', get_mac(iface) if iface else '--'))
    y = 14
    step = 9 if len(rows) >= 5 else 11
    for k, v in rows:
        put(d, 2, y + 1, k, F_LABEL)
        put(d, LCD_WIDTH - 2, y, v, F_BODY, align='r')
        y += step
    pills(d, idx, total)
    present(backend, im)


def screen_disks(backend, idx=4, total=6):
    im, d = new_screen()
    header(d, 'DISKS', time.strftime('%H:%M'))
    disks = get_disks()
    y = 15
    for i, dk in enumerate(disks):
        put(d, 2, y, f'BAY {i + 1}', F_LABEL)
        if not dk['present']:
            put(d, LCD_WIDTH - 2, y, 'empty', F_LABEL, align='r')
        else:
            temp = f"{dk['temp']}\u00b0C" if dk['temp'] is not None else '--'
            put(d, LCD_WIDTH - 2, y, dk['health'], F_LABEL, align='r')
            put(d, LCD_WIDTH - 38, y, temp, F_LABEL, align='r')
        y += 11
    pills(d, idx, total)
    present(backend, im)


def screen_clock(backend):
    """Night clock shown in auto mode when the backlight is at its night (low) level."""
    im, d = new_screen()
    put(d, LCD_WIDTH // 2, 14, time.strftime('%H:%M'), F_HERO, align='c')
    put(d, LCD_WIDTH // 2, 47, time.strftime('%a %d %b'), F_LABEL, align='c')
    present(backend, im)


_settings_cursor = 0


def screen_settings(backend):
    """Settings overlay opened by pressing both buttons together."""
    global _settings_cursor
    im, d = new_screen()
    header(d, 'SETTINGS', time.strftime('%H:%M'))
    rows = []
    for key, label, opts, labels in SETTINGS_SCHEMA:
        try:
            i = list(opts).index(SETTINGS.get(key))
        except ValueError:
            i = 0
        rows.append((label, labels[i]))
    if _settings_cursor >= len(rows):
        _settings_cursor = 0
    y = 14
    for i, (label, val) in enumerate(rows):
        sel = i == _settings_cursor
        if sel:
            d.rounded_rectangle([1, y - 1, LCD_WIDTH - 2, y + 8], radius=2, fill=1)
        put(d, 3, y, label, F_LABEL, fill=0 if sel else 1)
        put(d, LCD_WIDTH - 3, y, val, F_LABEL, fill=0 if sel else 1, align='r')
        y += 9
    put(d, LCD_WIDTH // 2, 54, 'BOTH = CLOSE', F_LABEL, align='c')
    present(backend, im, alert=False)


SCREENS = [screen_home, screen_storage, screen_network, screen_system, screen_disks]


# ---------- backlight state ----------

STATE_FILE = '/usr/local/lcd/display_state'
LIT_LEVELS = ('high', 'medium', 'low', 'auto')
LEVELS = LIT_LEVELS + ('off',)
POPUP_STEPS = {'high': 3, 'medium': 2, 'low': 1}
POPUP_SECONDS = 2.0


def auto_level(now=None):
    """Time-of-day backlight: high at midday, medium morning/evening, low at night."""
    h = time.localtime(now).tm_hour
    if 10 <= h < 17:
        return 'high'
    if 7 <= h < 10 or 17 <= h < 22:
        return 'medium'
    return 'low'


def effective_level(mode, now=None):
    """Concrete hardware level for a selected mode ('high'/'medium'/'low'/'auto'/'off')."""
    if mode == 'auto':
        return auto_level(now)
    return mode


def load_backlight_state():
    """Return (mode, last_on_mode); legacy 'on'/'off' file is still understood."""
    parts = read_file(STATE_FILE, '').strip().split()
    mode, last = 'high', 'high'
    if len(parts) == 1 and parts[0] in ('on', 'off'):
        mode = 'high' if parts[0] == 'on' else 'off'
    elif parts and parts[0] in LEVELS:
        mode = parts[0]
        if len(parts) >= 2 and parts[1] in LIT_LEVELS:
            last = parts[1]
        elif mode != 'off':
            last = mode
    return mode, last


def save_backlight_state(mode, last_on):
    try:
        with open(STATE_FILE, 'w') as f:
            f.write(f'{mode} {last_on}\n')
    except Exception as e:
        print(f'save backlight state failed: {e}')


def next_level(mode):
    """high -> medium -> low -> auto -> high (never turns the backlight off)"""
    try:
        return LIT_LEVELS[(LIT_LEVELS.index(mode) + 1) % len(LIT_LEVELS)]
    except ValueError:
        return 'high'


def show_backlight_popup(backend, mode, now=None):
    """Draw a small brightness popup over the last frame (mode is a lit mode)."""
    eff = effective_level(mode, now)
    base = LAST_IM
    im = base.copy() if base is not None else Image.new('1', (LCD_WIDTH, LCD_HEIGHT), 0)
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = 16, 13, 111, 51
    d.rounded_rectangle([x0, y0, x1, y1], radius=6, fill=0, outline=1, width=2)
    put(d, LCD_WIDTH // 2, y0 + 5, 'BACKLIGHT', F_LABEL, align='c')
    n, bw, gap = 3, 16, 3
    bx = (LCD_WIDTH - (n * bw + (n - 1) * gap)) // 2
    filled = POPUP_STEPS.get(eff, 0)
    for i in range(n):
        box = [bx, y0 + 17, bx + bw - 1, y0 + 21]
        if i < filled:
            d.rounded_rectangle(box, radius=2, fill=1)
        else:
            d.rounded_rectangle(box, radius=2, outline=1)
        bx += bw + gap
    label = f'AUTO {eff.upper()}' if mode == 'auto' else mode.upper()
    put(d, LCD_WIDTH // 2, y0 + 25, label, F_BODY, align='c')
    backend.write_image(im)


# ---------- user settings ----------

SETTINGS_FILE = '/usr/local/lcd/settings.json'
DIM_OPTIONS = (0, 60, 120, 300, 600, 900, 1800)
DIM_LABELS = ('OFF', '1m', '2m', '5m', '10m', '15m', '30m')
OFF_OPTIONS = (0, 300, 600, 900, 1800, 3600, 7200)
OFF_LABELS = ('OFF', '5m', '10m', '15m', '30m', '1h', '2h')
ROT_OPTIONS = (0, 5, 10, 15, 30, 60)
ROT_LABELS = ('OFF', '5s', '10s', '15s', '30s', '60s')
DEFAULT_SETTINGS = {'dim_after': 0, 'off_after': 0, 'rotate': 0, 'night_clock': False}
SETTINGS_SCHEMA = [
    ('dim_after', 'DIM', DIM_OPTIONS, DIM_LABELS),
    ('off_after', 'OFF', OFF_OPTIONS, OFF_LABELS),
    ('rotate', 'ROTATE', ROT_OPTIONS, ROT_LABELS),
    ('night_clock', 'CLOCK', (False, True), ('OFF', 'ON')),
]
SETTINGS = dict(DEFAULT_SETTINGS)


def load_settings():
    global SETTINGS
    s = dict(DEFAULT_SETTINGS)
    try:
        data = json.loads(read_file(SETTINGS_FILE, '{}'))
        if isinstance(data, dict):
            for k in DEFAULT_SETTINGS:
                if k in data:
                    s[k] = data[k]
    except Exception:
        pass
    if s.get('dim_after') not in DIM_OPTIONS:
        s['dim_after'] = 0
    if s.get('off_after') not in OFF_OPTIONS:
        s['off_after'] = 0
    if s.get('rotate') not in ROT_OPTIONS:
        s['rotate'] = 0
    s['night_clock'] = bool(s.get('night_clock'))
    SETTINGS = s
    return s


def save_settings():
    try:
        with open(SETTINGS_FILE, 'w') as f:
            json.dump(SETTINGS, f)
    except Exception as e:
        print(f'save settings failed: {e}')


def cycle_setting(row):
    """Advance the value of settings row (0..3) and persist it."""
    key, _, opts, _ = SETTINGS_SCHEMA[row]
    cur = SETTINGS.get(key)
    try:
        i = list(opts).index(cur)
    except ValueError:
        i = -1
    SETTINGS[key] = opts[(i + 1) % len(opts)]
    save_settings()
    return SETTINGS[key]


# ---------- power / boot screens ----------

def draw_power_icon(d, cx, cy, r=9):
    """Power symbol: open ring with a vertical bar in the gap."""
    d.arc([cx - r, cy - r, cx + r, cy + r], start=300, end=240, fill=1, width=2)
    d.line([cx, cy - r - 1, cx, cy + 1], fill=1, width=2)


def screen_power(backend, kind):
    """Shown on SIGTERM while DSM is rebooting or shutting down."""
    im, d = new_screen()
    draw_power_icon(d, LCD_WIDTH // 2, 21)
    title = 'REBOOTING' if kind == 'reboot' else 'SHUTTING DOWN'
    put(d, LCD_WIDTH // 2, 38, title, F_IP, align='c')
    put(d, LCD_WIDTH // 2, 52, 'please wait', F_LABEL, align='c')
    backend.write_image(im)


SHUTDOWN_PROMPT_SECONDS = 10.0


def screen_shutdown_prompt(backend, remaining):
    """Confirmation screen after the power button: top button = yes, wait = cancel."""
    im, d = new_screen()
    draw_power_icon(d, LCD_WIDTH // 2, 12, r=7)
    put(d, LCD_WIDTH // 2, 24, 'SHUTDOWN?', F_IP, align='c')
    put(d, LCD_WIDTH // 2, 39, 'TOP = YES', F_LABEL, align='c')
    put(d, LCD_WIDTH // 2, 51, f'CANCEL IN {max(0, int(remaining))}s', F_LABEL, align='c')
    present(backend, im, alert=False)


def boot_ready():
    """True once multi-user.target is active (DSM has finished booting)."""
    try:
        out = subprocess.run(['systemctl', 'is-active', 'multi-user.target'],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=2).stdout
        if isinstance(out, bytes):
            out = out.decode('utf-8', 'ignore')
        return out.strip() == 'active'
    except Exception:
        return True


# Iomega swirl boot logo (128x64, 1-bit PNG): the same mark the BIOS draws at POST,
# so the first splash frame is pixel-identical to the firmware screen.
LOGO_B64 = (
    'iVBORw0KGgoAAAANSUhEUgAAAIAAAABAAQAAAAD6rULSAAAA9klEQVR42rWTPW7CQBBG364tcEFil6kiDpA7'
    'mJMFlzlSyi19DBcUlKsICZAcliZKZj4QXaayn76fnbUMdyfJ+7II6Uv+fY4AG1onCKV4z7KwzRa0M+3JZnQzh9qC9cgl'
    'upZEcS3vwNaCGegHY5mByWSEvaxWJeDZtdiJUCfa4WxhZvGXGoFsjRECNA4w0UH3oAVYK7hRDJANSLeKe2DSDFWEJOeI'
    'gwPJWzZ0VD5jz8KDA28eHPm0h3uB3n39GpoPq3jVfcKky3UKsnosqABOo1gaVcw7UdSquHwJ4Ky9k/5AKqiGB9v9XO6o'
    'YCeelVrCt/Y88a9zBQnXOgoJHmLfAAAAAElFTkSuQmCC'
)
_LOGO_IM = None


def logo_image():
    """Decode the embedded Iomega logo once; returns a 128x64 mode '1' image."""
    global _LOGO_IM
    if _LOGO_IM is None:
        import base64
        import io
        _LOGO_IM = Image.open(io.BytesIO(base64.b64decode(LOGO_B64))).convert('1')
    return _LOGO_IM


def screen_splash(backend, dots=None):
    """Boot splash. dots=None: BIOS logo frame only (seamless handoff).
    dots=N: same swirl plus 'booting DSM' with N dots, right of the logo."""
    im = Image.new('1', (LCD_WIDTH, LCD_HEIGHT), 0)
    im.paste(logo_image(), (0, 0))
    if dots is not None:
        d = ImageDraw.Draw(im)
        put(d, 76, 20, 'booting', F_LABEL)
        put(d, 76, 34, 'DSM' + '.' * dots, F_LABEL)
    backend.write_image(im)


def detect_power_action():
    """Return 'reboot' / 'shutdown' while systemd is isolating to that target, else None.

    A plain `systemctl restart px4-lcd.service` has no target job, so it won't flash
    the shutdown screen.
    """
    try:
        out = subprocess.run(['systemctl', 'list-jobs', '--no-legend'],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=2).stdout
        if isinstance(out, bytes):
            out = out.decode('utf-8', 'ignore')
    except Exception:
        out = ''
    if 'reboot.target' in out:
        return 'reboot'
    if 'poweroff.target' in out or 'halt.target' in out:
        return 'shutdown'
    return None


# ---------- main loop ----------

def main():
    global _settings_cursor
    backend = PortBackend()
    backend.open()
    backend.init_display()

    backlight = None
    try:
        backlight = Backlight()
        backlight.open()
    except Exception as e:
        print(f'backlight unavailable: {e}')
        backlight = None

    level, last_on = load_backlight_state()
    applied_eff = effective_level(level)

    def set_hw(name):
        if backlight is not None:
            try:
                backlight.set_level(name)
            except Exception as e:
                print(f'backlight set failed: {e}')

    def apply_backlight(new_level, new_last):
        """Persist + apply; returns True when the panel is lit (needs a redraw)."""
        nonlocal level, last_on, applied_eff
        level, last_on = new_level, new_last
        applied_eff = effective_level(level)
        save_backlight_state(level, last_on)
        set_hw(applied_eff)
        return level != 'off'

    set_hw(applied_eff)
    load_settings()

    stop_flag = {'requested': False}

    def _on_term(signum, frame):
        stop_flag['requested'] = True

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    # grab the power button as early as possible: even while the boot splash is
    # still up, a press must not reach acpid/logind and shut the NAS down directly
    powerkey = PowerKey()
    powerkey.open()

    if level != 'off':
        # boot splash: exact BIOS logo frame first, then animated dots until
        # DSM reaches multi-user (capped at 5 min)
        try:
            screen_splash(backend)  # logo only: same frame the BIOS leaves on screen
        except Exception as e:
            print(f'splash error: {e}')
        boot_deadline = time.time() + 300
        if not boot_ready():
            time.sleep(0.35)
            dots = 0
            while time.time() < boot_deadline:
                try:
                    screen_splash(backend, dots % 4)
                except Exception as e:
                    print(f'splash error: {e}')
                    break
                powerkey.poll()  # keeps scanning until the evdev nodes exist
                if boot_ready():
                    time.sleep(0.4)
                    break
                dots += 1

    buttons = GpioButtons()
    try:
        buttons.open()
        have_buttons = True
    except OSError as e:
        print(f'buttons unavailable: {e}')
        have_buttons = False

    powerkey.poll()

    index = 0
    refresh_at = 0.0
    popup_until = 0.0
    poll_interval = 0.03
    refresh_interval = 10.0
    idle_dim = False
    idle_off = False
    in_settings = False
    settings_return = 0
    last_activity = time.time()
    swallow = {'select': False, 'scroll': False}
    rotate_at = (last_activity + SETTINGS['rotate']) if SETTINGS['rotate'] else 0.0
    prompt_until = 0.0       # shutdown prompt deadline (0 = not shown)
    prompt_was_off = False   # backlight was off when the prompt opened
    prompt_shown = None      # last countdown value drawn
    shutting_down = False    # confirmed: keep the SHUTTING DOWN screen up
    shutdown_screen_at = 0.0
    last_power_evt = 0.0

    try:
        while True:
            if stop_flag['requested']:
                # systemd stopping us for reboot/poweroff: leave a status screen
                if level != 'off':
                    kind = detect_power_action()
                    if kind:
                        try:
                            screen_power(backend, kind)
                        except Exception as e:
                            print(f'power screen error: {e}')
                break
            now = time.time()
            s = SETTINGS
            # power button (ACPI KEY_POWER, grabbed): open/cancel the shutdown prompt
            for pev in powerkey.poll():
                if pev != 'power_down' or now - last_power_evt < 0.5:
                    continue
                last_power_evt = now
                last_activity = now
                if shutting_down:
                    continue
                if prompt_until:
                    # second press cancels
                    prompt_until = 0.0
                    prompt_shown = None
                    if prompt_was_off:
                        prompt_was_off = False
                        set_hw('off')
                    refresh_at = 0.0
                    print('shutdown prompt cancelled by power key')
                    continue
                prompt_until = now + SHUTDOWN_PROMPT_SECONDS
                prompt_shown = None
                popup_until = 0.0
                if level == 'off':
                    prompt_was_off = True
                    set_hw(effective_level(last_on))
                elif idle_off or idle_dim:
                    idle_off = False
                    idle_dim = False
                    set_hw(applied_eff)
                print('shutdown prompt opened')
            if level != 'off':
                # auto mode: re-evaluate time of day (redraws happen every 10 s anyway)
                eff = effective_level(level)
                if eff != applied_eff:
                    applied_eff = eff
                    if not idle_dim and not idle_off:
                        set_hw(eff)
                if not prompt_until and not shutting_down:
                    # inactivity dim / screen-off (temporary, does not change saved mode)
                    idle = now - last_activity
                    if s['off_after'] and idle >= s['off_after']:
                        if not idle_off:
                            idle_off = True
                            idle_dim = False
                            set_hw('off')
                    elif s['dim_after'] and idle >= s['dim_after']:
                        if not idle_dim and not idle_off:
                            idle_dim = True
                            set_hw('low')
                    # auto screen rotation (paused while settings overlay is open)
                    if s['rotate'] and not in_settings and not idle_off:
                        if rotate_at == 0.0:
                            rotate_at = now + s['rotate']
                        elif now >= rotate_at:
                            index = (index + 1) % len(SCREENS)
                            refresh_at = 0.0
                            rotate_at = now + s['rotate']
            if prompt_until and now >= prompt_until:
                # nobody confirmed: cancel and go back to the normal screen
                prompt_until = 0.0
                prompt_shown = None
                if prompt_was_off:
                    prompt_was_off = False
                    set_hw('off')
                refresh_at = 0.0
                print('shutdown prompt timed out, cancelled')
            if shutting_down:
                if now >= shutdown_screen_at:
                    try:
                        screen_power(backend, 'shutdown')
                    except Exception as e:
                        print(f'power screen error: {e}')
                    shutdown_screen_at = now + 2.0
            elif prompt_until:
                sec = max(0, int(prompt_until - now))
                if prompt_shown != sec:
                    try:
                        screen_shutdown_prompt(backend, prompt_until - now)
                    except Exception as e:
                        print(f'prompt screen error: {e}')
                    prompt_shown = sec
            elif level != 'off' and popup_until and now >= popup_until:
                popup_until = 0.0
                refresh_at = 0.0
            if (not prompt_until and not shutting_down and level != 'off' and not idle_off
                    and not popup_until and now >= refresh_at):
                clock_mode = (not in_settings and s['night_clock'] and level == 'auto'
                              and applied_eff == 'low'
                              and (now - last_activity) > 15)
                try:
                    if in_settings:
                        screen_settings(backend)
                    elif clock_mode:
                        screen_clock(backend)
                    else:
                        SCREENS[index](backend, index, len(SCREENS))
                except Exception as e:
                    print(f'screen {index} error: {e}')
                refresh_at = time.time() + refresh_interval

            if have_buttons:
                for ev in buttons.poll():
                    if prompt_until:
                        if ev == 'scroll_down':
                            # upper (top) button confirms: start the shutdown sequence
                            prompt_until = 0.0
                            prompt_shown = None
                            if prompt_was_off:
                                prompt_was_off = False
                                set_hw(effective_level(last_on))
                            shutting_down = True
                            shutdown_screen_at = 0.0
                            swallow['select'] = False
                            swallow['scroll'] = False
                            print('shutdown confirmed from LCD')
                            try:
                                subprocess.Popen(['/usr/syno/sbin/synopoweroff'],
                                                 stdin=subprocess.DEVNULL,
                                                 stdout=subprocess.DEVNULL,
                                                 stderr=subprocess.DEVNULL)
                            except Exception as e:
                                print(f'synopoweroff failed: {e}')
                        continue
                    if shutting_down:
                        continue
                    name, kind = ev.rsplit('_', 1)
                    if kind == 'down':
                        last_activity = time.time()
                        was_idle = idle_dim or idle_off
                        if was_idle:
                            # wake from inactivity: restore light, swallow this press
                            idle_dim = False
                            idle_off = False
                            set_hw(applied_eff)
                            refresh_at = 0.0
                        if name == 'both':
                            # both buttons together: toggle the settings overlay
                            swallow['select'] = False
                            swallow['scroll'] = False
                            if level != 'off':
                                in_settings = not in_settings
                                popup_until = 0.0
                                if in_settings:
                                    settings_return = index
                                    _settings_cursor = 0
                                    rotate_at = 0.0
                                else:
                                    index = settings_return
                                    if s['rotate']:
                                        rotate_at = last_activity + s['rotate']
                                refresh_at = 0.0
                            continue
                        if was_idle:
                            swallow[name] = True
                            continue
                        if s['rotate'] and not in_settings:
                            rotate_at = last_activity + s['rotate']
                        continue
                    if kind == 'long':
                        last_activity = time.time()
                        if swallow.get(name):
                            continue
                        if ev == 'select_long':
                            # lower button: cycle high -> medium -> low -> auto -> high
                            nl = last_on if level == 'off' else next_level(level)
                            apply_backlight(nl, nl)
                            idle_dim = False
                            idle_off = False
                            show_backlight_popup(backend, nl)
                            popup_until = time.time() + POPUP_SECONDS
                        elif ev == 'scroll_long':
                            # upper button: backlight off / on
                            if level == 'off':
                                nl = last_on
                                apply_backlight(nl, nl)
                                idle_dim = False
                                idle_off = False
                                show_backlight_popup(backend, nl)
                                popup_until = time.time() + POPUP_SECONDS
                            else:
                                apply_backlight('off', level)
                                idle_dim = False
                                idle_off = False
                                popup_until = 0.0
                        if s['rotate'] and not in_settings:
                            rotate_at = time.time() + s['rotate']
                        continue
                    # kind == 'up'
                    last_activity = time.time()
                    if swallow.get(name):
                        swallow[name] = False
                        continue
                    if level == 'off':
                        continue
                    if buttons.long_sent[name]:
                        continue
                    if in_settings:
                        # Settings: lower = next row, upper = change value
                        if name == 'select':
                            _settings_cursor = (_settings_cursor + 1) % len(SETTINGS_SCHEMA)
                            refresh_at = 0.0
                        elif name == 'scroll':
                            key = SETTINGS_SCHEMA[_settings_cursor][0]
                            cycle_setting(_settings_cursor)
                            last_activity = time.time()
                            if key == 'rotate':
                                rotate_at = (last_activity + SETTINGS['rotate']) if SETTINGS['rotate'] else 0.0
                            refresh_at = 0.0
                        continue
                    if name == 'select':
                        index = (index + 1) % len(SCREENS)
                    else:
                        index = (index - 1) % len(SCREENS)
                    popup_until = 0.0
                    refresh_at = 0.0
                    if s['rotate']:
                        rotate_at = time.time() + s['rotate']
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        pass
    finally:
        if have_buttons:
            buttons.close()
        powerkey.close()
        if backlight is not None:
            backlight.close()
        backend.close()


if __name__ == '__main__':
    main()
