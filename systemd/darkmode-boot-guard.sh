#!/bin/sh
# Boot guard for "Dark Mode for DSM" (dsm-dark-mode).
# Wired in through a systemd drop-in (/etc/systemd/system/pkgctl-dsm-dark-mode.service.d/override.conf)
# that replaces ExecStart and ExecStop, so package updates do not remove it.
#
# Why: the package rebuilds its stylesheet on every start (darkgen.py: 1-10 minutes of
# one core on this Atom) and on every stop it rewrites the stylesheet to the "off"
# variant. After a reboot that means a full rebuild at every boot.
#   start : only rebuild when DSM or the package changed, or the theme is missing /
#           off / not in "ok" state.
#   stop  : during shutdown/reboot keep the stylesheet as-is (only clear the enabled
#           flags) so the next boot skips the rebuild; a real user-initiated stop
#           still runs the package's own stop (theme off).

PKG=dsm-dark-mode
TARGET=/volume1/@appstore/dsm-dark-mode
VAR=/var/packages/$PKG/var
UI=$TARGET/ui
STAMP=$VAR/guard.stamp

stamp="$(cat /etc/VERSION /etc.defaults/VERSION 2>/dev/null | md5sum | cut -d' ' -f1)-$(grep '^version=' "/var/packages/$PKG/INFO" 2>/dev/null | md5sum | cut -d' ' -f1)"

if [ "$1" = "--stop" ]; then
    if systemctl list-jobs --no-legend 2>/dev/null | grep -qE 'reboot\.target|poweroff\.target|halt\.target|kexec\.target|shutdown\.target'; then
        rm -f "$VAR/enabled" "/var/packages/$PKG/enabled"
        exit 0
    fi
    /usr/syno/sbin/synopkgctl stop "$PKG"
    rc=$?
    rm -f "/var/packages/$PKG/enabled"
    exit $rc
fi

mkdir -p "$VAR"
touch "$VAR/enabled" "/var/packages/$PKG/enabled"

if [ "$1" = "--mark" ]; then
    printf '%s\n' "$stamp" > "$STAMP"
    echo "guard stamp: $stamp"
    exit 0
fi

need=0
[ -f "$UI/style.css" ] || need=1
grep -Eq '"state": *"ok"' "$UI/status.json" 2>/dev/null || need=1
[ "$(cat "$STAMP" 2>/dev/null)" = "$stamp" ] || need=1

if [ "$need" = 0 ]; then
    exit 0
fi

printf '%s\n' "$stamp" > "$STAMP"
su -s /bin/sh -c "nohup $TARGET/bin/darkmode-regen 30 </dev/null >/dev/null 2>&1 &" sc-dsm-dark-mode
exit 0
