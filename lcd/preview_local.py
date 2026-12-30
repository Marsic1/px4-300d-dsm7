#!/usr/bin/env python3
"""Local preview of lcd_ui screens with fake data (Aileron font ships with Pillow)."""
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lcd_ui

lcd_ui.get_local_ip = lambda: '192.168.1.10'
lcd_ui.get_hostname = lambda: 'PX4-300D'
lcd_ui.get_load_avg = lambda: [0.57, 1.07, 1.36]
lcd_ui.cpu_usage = lambda: 31.0
lcd_ui.memory_usage = lambda: 27.0
lcd_ui.get_cpu_temp = lambda: 42.0
lcd_ui.get_uptime_str = lambda: '2h 15m'
lcd_ui.get_dsm_version = lambda: '7.2.2-72806'
lcd_ui.get_kernel = lambda: '4.4.302+'
lcd_ui.get_md_status = lambda dev: 'UUU'
lcd_ui.get_md_sync = lambda: None
lcd_ui._disk_info = lambda mp: (65.0, 1.5, 2.3) if mp == '/' else (12.4, 730.0, 5890.0)
lcd_ui.mount_exists = lambda mp: True
lcd_ui.get_net_rate = lambda: ('eth1', 4.2, 2.9)
lcd_ui.get_link_speed = lambda iface: 1000
lcd_ui.get_mac = lambda iface: '00:11:32:00:00:01'
lcd_ui._primary_iface = lambda: 'eth1'
lcd_ui.get_ts_ip = lambda: '100.64.0.10'
lcd_ui.get_ups = lambda: None
lcd_ui.get_alert = lambda: None
lcd_ui.get_disks = lambda: [
    {'name': 'sata1', 'present': True, 'temp': 46, 'health': 'OK'},
    {'name': 'sata2', 'present': True, 'temp': 44, 'health': 'OK'},
    {'name': 'sata3', 'present': True, 'temp': None, 'health': 'STBY'},
    {'name': 'sata4', 'present': False, 'temp': None, 'health': '--'},
]
lcd_ui.SETTINGS = dict(lcd_ui.DEFAULT_SETTINGS, dim_after=300, off_after=900, rotate=10, night_clock=True)


class Capture:
    def __init__(self, name):
        self.name = name

    def write_image(self, im):
        big = im.resize((im.width * 3, im.height * 3), Image.NEAREST)
        big.save(os.path.join(HERE, 'preview', self.name + '.png'))


if __name__ == '__main__':
    screens = [('home', lcd_ui.screen_home), ('storage', lcd_ui.screen_storage),
               ('network', lcd_ui.screen_network), ('system', lcd_ui.screen_system),
               ('disks', lcd_ui.screen_disks)]
    for i, (name, fn) in enumerate(screens):
        fn(Capture(name), i, len(screens))
        print('rendered', name)
    lcd_ui._settings_cursor = 2
    lcd_ui.screen_settings(Capture('settings'))
    print('rendered settings')
    lcd_ui.screen_clock(Capture('clock'))
    print('rendered clock')
    lcd_ui.get_alert = lambda: 'RAID md2 DEGRADED'
    lcd_ui.screen_home(Capture('alert'), 0, len(screens))
    print('rendered alert')
