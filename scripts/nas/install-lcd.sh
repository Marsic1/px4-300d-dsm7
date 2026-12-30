#!/bin/sh
# install-lcd.sh - install the userspace PX4-300D front-LCD UI on DSM.
# Run as root on the NAS from a checkout of this repository:
#   sh scripts/nas/install-lcd.sh
# Installs: /usr/local/lcd/{lcd_ui.py,port_backend.py,px4_backlight.py,pylibs/},
#           /etc/systemd/system/px4-lcd.service (enabled, started before sysinit.target).
set -e
[ "$(id -u)" = 0 ] || { echo "install-lcd.sh: run as root" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
SRC="$REPO/lcd"
DST=/usr/local/lcd
WHEEL="$SRC/dist/pillow-10.4.0-cp38-cp38-manylinux_2_17_x86_64.whl"

[ -f "$SRC/lcd_ui.py" ] || { echo "cannot find $SRC/lcd_ui.py" >&2; exit 1; }
[ -f "$WHEEL" ] || { echo "cannot find $WHEEL" >&2; exit 1; }

mkdir -p "$DST/pylibs"
if [ -f "$DST/lcd_ui.py" ]; then
    cp "$DST/lcd_ui.py" "$DST/lcd_ui.py.prev"   # keep the previous UI for rollback
fi
cp "$SRC/lcd_ui.py" "$SRC/port_backend.py" "$SRC/px4_backlight.py" "$DST/"
chmod 755 "$DST/lcd_ui.py"

if [ ! -d "$DST/pylibs/PIL" ]; then
    echo "unpacking Pillow into $DST/pylibs"
    python3 -m zipfile -e "$WHEEL" "$DST/pylibs"
fi
PYTHONPATH="$DST/pylibs" python3 -c 'from PIL import Image, ImageDraw, ImageFont; print("PIL ok")'

cp "$REPO/systemd/px4-lcd.service" /etc/systemd/system/px4-lcd.service
systemctl daemon-reload
systemctl enable px4-lcd.service 2>/dev/null || true
systemctl restart px4-lcd.service
sleep 3
systemctl --no-pager status px4-lcd.service | head -6 || true
journalctl -u px4-lcd --no-pager -n 5 2>/dev/null | tail -3 || true
