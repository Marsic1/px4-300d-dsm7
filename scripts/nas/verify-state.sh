#!/bin/sh
# verify-state.sh - read-only report of the PX4-300D state produced by this repo.
# Run as root on DSM:   sh verify-state.sh
# Nothing is modified; use it after a reboot or an update to see what is (not) in place.
HERE=$(cd "$(dirname "$0")" && pwd)
say() { printf '\n== %s\n' "$*"; }

say "system"
uname -a
grep -E '^(productversion|buildnumber|smallfixnumber)=' /etc/VERSION | tr '\n' ' '; echo
uptime

say "boot cmdline (kexecboot at the end = kexec'd from ARC initrd)"
cat /proc/cmdline

say "SATA-hosted ARC boot (/dev/sata1p4, label ARCBOOT)"
if [ -b /dev/sata1p4 ]; then
    parted -m -s /dev/sata1 unit s print 2>/dev/null | grep ':ARCBOOT:' || echo "no ARCBOOT partition on /dev/sata1"
    debugfs -R "stats" /dev/sata1p4 2>/dev/null | grep -E 'volume name|Block count|Free blocks'
    debugfs -R "ls -l /" /dev/sata1p4 2>/dev/null | grep -E 'bzImage-arc|initrd-arc'
else
    echo "/dev/sata1p4 not present"
fi

say "DOM ARC3 (/dev/synoboot3)"
if [ -b /dev/synoboot3 ]; then
    debugfs -R "stats" /dev/synoboot3 2>/dev/null | grep -E 'volume name|UUID|Block count|Free blocks'
    printf 'modules: '
    debugfs -R "ls -p /modules" /dev/synoboot3 2>/dev/null | awk -F/ '$6!="." && $6!=".." && $6!="" {printf "%s ", $6}'; echo
    printf 'lkms: '
    debugfs -R "ls -p /lkms" /dev/synoboot3 2>/dev/null | awk -F/ '$6!="." && $6!=".." && $6!="" {printf "%s ", $6}'; echo
else
    echo "/dev/synoboot3 not present"
fi

say "GRUB config on ARC1 (/dev/synoboot1)"
if [ -f "$HERE/fat_grub.py" ]; then
    python3 "$HERE/fat_grub.py" info
else
    echo "fat_grub.py not found next to this script"
fi

say "LCD UI"
systemctl is-active px4-lcd.service
ls -l /usr/local/lcd/lcd_ui.py /usr/local/lcd/port_backend.py /usr/local/lcd/px4_backlight.py 2>&1
printf 'settings: '; cat /usr/local/lcd/settings.json 2>/dev/null; echo
printf 'display_state: '; cat /usr/local/lcd/display_state 2>/dev/null; echo
journalctl -u px4-lcd --no-pager 2>/dev/null | grep -m1 'power key grabbed' || echo "power key grab line not in current journal"

say "power button input devices"
for d in /sys/class/input/event*/device/name; do printf '  %s: %s\n' "$d" "$(cat "$d")"; done 2>/dev/null

say "systemd units / package tweaks"
systemctl is-active px4-lcd tailscaled pkgctl-dsm-dark-mode pkgctl-SynologyApplicationService 2>&1 | paste -sd' '
printf 'dark-mode ExecStart: '; systemctl show -p ExecStart pkgctl-dsm-dark-mode.service 2>/dev/null | cut -c1-160
[ -f /etc/systemd/system/pkg-SynologyApplicationService-notification_send.service.d/override.conf ] && echo "SAS notification override installed"
printf 'dark-mode guard stamp: '; cat /var/packages/dsm-dark-mode/var/guard.stamp 2>/dev/null
printf 'dark-mode status: '; cat /volume1/@appstore/dsm-dark-mode/ui/status.json 2>/dev/null; echo
printf 'packages: '; ls /var/packages 2>/dev/null | tr '\n' ' '; echo
