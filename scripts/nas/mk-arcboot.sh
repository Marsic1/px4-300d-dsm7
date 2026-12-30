#!/bin/sh
# mk-arcboot.sh - create the ARCBOOT GPT partition in the free gap between partition 2
# (swap) and partition 3 (data) of a DSM data disk.  The gap is ~127 MiB on the 3 TB
# HUA723030ALA640 disks used in the PX4-300D; it lies outside md0/md1/md2, so the RAID
# is not touched.  Run as root on DSM.  Usage: mk-arcboot.sh [/dev/sata1]
set -e
DISK="${1:-/dev/sata1}"
[ "$(id -u)" = 0 ] || { echo "mk-arcboot.sh: run as root" >&2; exit 1; }
[ -b "$DISK" ] || { echo "no such block device: $DISK" >&2; exit 1; }

if parted -m -s "$DISK" unit s print | grep -q ':ARCBOOT:'; then
    echo "$DISK: ARCBOOT partition already exists"
    exit 0
fi

LAYOUT=$(parted -m -s "$DISK" unit s print free)
P2END=$(echo "$LAYOUT" | awk -F: '$1=="2"{gsub("s","",$3); print $3}')
P3START=$(echo "$LAYOUT" | awk -F: '$1=="3"{gsub("s","",$2); print $2}')
if [ -z "$P2END" ] || [ -z "$P3START" ]; then
    echo "cannot find partitions 2 and 3 on $DISK" >&2
    exit 1
fi
GAP=$(echo "$LAYOUT" | awk -F: -v a="$P2END" -v b="$P3START" '
    $5 ~ /^free/ {
        s=$2; e=$3; sz=$4
        gsub("s","",s); gsub("s","",e); gsub("s","",sz)
        if (s+0 > a+0 && e+0 < b+0 && sz+0 >= 130000) print $2, $3
    }')
if [ -z "$GAP" ]; then
    echo "no free gap >= 130000 sectors between p2 and p3 on $DISK" >&2
    echo "(ARCBOOT needs ~127 MiB for bzImage-arc 7 MB + initrd-arc 121 MB)" >&2
    exit 1
fi
START=$(echo "$GAP" | awk '{print $1}')
END=$(echo "$GAP" | awk '{print $2}')
echo "$DISK: creating ARCBOOT partition $START..$END"
parted -s -a none "$DISK" mkpart ARCBOOT ext2 "$START" "$END"
partprobe "$DISK" 2>/dev/null || true
[ -b "${DISK}p4" ] || { blockdev --rereadpt "$DISK" 2>/dev/null || true; udevadm settle 2>/dev/null || true; }
if [ ! -b "${DISK}p4" ]; then
    # DSM has no partx/kpartx/mdev: create the node from sysfs (major:minor)
    MM=$(cat "/sys/class/block/$(basename "$DISK")p4/dev")
    mknod "${DISK}p4" b "${MM%:*}" "${MM#*:}"
fi
ls -la "${DISK}p4"
parted -s "$DISK" unit s print free | tail -8
