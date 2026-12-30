#!/bin/sh
# install-darkmode-guard.sh - stop "Dark Mode for DSM" (dsm-dark-mode) from rebuilding
# its stylesheet for 1-10 minutes on every boot (darkgen.py on the Atom).
# Prerequisite: the dsm-dark-mode package is installed (SynoCommunity).
# Run as root on DSM from a checkout of this repository:
#   sh scripts/nas/install-darkmode-guard.sh
set -e
[ "$(id -u)" = 0 ] || { echo "install-darkmode-guard.sh: run as root" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)

install -m 755 "$REPO/systemd/darkmode-boot-guard.sh" /usr/local/bin/darkmode-boot-guard.sh
mkdir -p /etc/systemd/system/pkgctl-dsm-dark-mode.service.d
cp "$REPO/systemd/darkmode-override.conf" /etc/systemd/system/pkgctl-dsm-dark-mode.service.d/override.conf
systemctl daemon-reload
echo "installed. guard:"
/usr/local/bin/darkmode-boot-guard.sh --mark || true
echo "current ExecStart:"
systemctl show -p ExecStart pkgctl-dsm-dark-mode.service 2>/dev/null || true
