#!/bin/sh
# install-sas-notification-fix.sh - keep SynologyApplicationService (Photos / Drive)
# working when QuickConnect is uninstalled or stopped.
# SAS's notification_send needs libsynorelayd.so.7 (shipped by QuickConnect); starting
# the SAS package through synopkgctl also deletes the /usr/local/bin/notification_send
# symlink.  This drop-in points the unit straight at the real binary.
# Run as root on DSM from a checkout of this repository.
set -e
[ "$(id -u)" = 0 ] || { echo "install-sas-notification-fix.sh: run as root" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
D=/etc/systemd/system/pkg-SynologyApplicationService-notification_send.service.d
mkdir -p "$D"
cp "$REPO/systemd/sas-notification_send-override.conf" "$D/override.conf"
systemctl daemon-reload
systemctl restart pkg-SynologyApplicationService-notification_send.service 2>/dev/null || true
echo "installed $D/override.conf"
