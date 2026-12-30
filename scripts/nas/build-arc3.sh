#!/bin/sh
# build-arc3.sh - build a smaller ARC3 ext4 image from the ARC 1.4.8 stick's ARC3
# partition, keeping only the geminilake (DS423+) kernel modules and redpill LKMs.
# The stock ARC3 is 1947 MiB; the internal DOM only has 956 MiB, so ARC3 has to fit
# in 854 MiB (218624 x 4 KiB blocks).  Same label (ARC3) and UUID as the stock
# partition are preserved because ARC/GRUB look the partition up by label.
#
# Usage: build-arc3.sh <src_p3> <out.img> [size_mb=854]
#   src_p3 : ARC3 partition device of the ARC stick, e.g. /dev/sdb3
#            (for arc.img: losetup -fP --show arc.img  ->  /dev/loop0p3)
#   out.img: output image (needs ~900 MiB free; use a /volume1 path, /tmp is 1 GiB)
# Run as root on DSM (needs debugfs, mke2fs, e2fsck).  Afterwards: dom-write.py out.img
set -e
SRC="${1:?usage: build-arc3.sh <src_p3> <out.img> [size_mb]}"
OUT="${2:?usage: build-arc3.sh <src_p3> <out.img> [size_mb]}"
SIZE_MB="${3:-854}"
[ "$(id -u)" = 0 ] || { echo "build-arc3.sh: run as root" >&2; exit 1; }
[ -b "$SRC" ] || { echo "no such block device: $SRC" >&2; exit 1; }

LABEL=$(debugfs -R "stats" "$SRC" 2>/dev/null | sed -n 's/^Filesystem volume name:[[:space:]]*//p')
UUID=$(debugfs -R "stats" "$SRC" 2>/dev/null | sed -n 's/^Filesystem UUID:[[:space:]]*//p')
[ "$LABEL" = "ARC3" ] || { echo "$SRC is not labelled ARC3 (got '$LABEL')" >&2; exit 1; }
[ -n "$UUID" ] || { echo "cannot read UUID of $SRC" >&2; exit 1; }
echo "source ARC3: label=$LABEL uuid=$UUID"

OUTDIR=$(dirname "$OUT")
mkdir -p "$OUTDIR"
AVAIL_KB=$(df -Pk "$OUTDIR" | awk 'NR==2 {print $4}')
NEED_KB=$(( SIZE_MB * 1024 + 600 * 1024 ))
if [ "$AVAIL_KB" -lt "$NEED_KB" ]; then
    echo "$OUTDIR has $(( AVAIL_KB / 1024 )) MiB free, need ~$(( NEED_KB / 1024 )) MiB (extract + image); pick another out.img path" >&2
    exit 1
fi

TMP=$(mktemp -d "${TMPDIR:-/tmp}/arc3.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/root"
echo "extracting $SRC to $TMP/root (needs ~450 MiB)"
if ! debugfs -R "rdump / $TMP/root" "$SRC" >"$TMP/rdump.log" 2>&1; then
    echo "extraction failed:" >&2
    tail -5 "$TMP/rdump.log" >&2
    exit 1
fi
[ -f "$TMP/root/bzImage-arc" ] || { echo "extraction failed: $TMP/root/bzImage-arc missing" >&2; exit 1; }

# Things that must not travel into the new image: shell history, generated SSH
# host keys (regenerated on first boot) and the lost+found placeholder.
rm -f "$TMP/root/.bash_history" "$TMP/root/.ash_history"
rm -f "$TMP/root"/ssh/ssh_host_*
rm -rf "$TMP/root/lost+found"

echo "trimming modules/ and lkms/ to geminilake only"
mkdir -p "$TMP/root/modules" "$TMP/root/lkms"
for f in "$TMP/root/modules"/*; do
    case "$(basename "$f")" in
        geminilake-4.4.302.tgz|firmware.tgz|VERSION) ;;
        *) rm -rf "$f" ;;
    esac
done
for f in "$TMP/root/lkms"/*; do
    case "$(basename "$f")" in
        rp-geminilake-*|VERSION) ;;
        *) rm -rf "$f" ;;
    esac
done

echo "creating ${SIZE_MB} MiB ext4 image $OUT"
rm -f "$OUT"
truncate -s "${SIZE_MB}M" "$OUT"
mke2fs -t ext4 -b 4096 -L ARC3 -U "$UUID" -d "$TMP/root" -F "$OUT" >/dev/null
sync
e2fsck -fn "$OUT" | tail -2
debugfs -R "stats" "$OUT" 2>/dev/null | grep -E 'volume name|UUID|Block count|Free blocks|Inode count'
echo "done: $OUT  (next: python3 dom-write.py $OUT)"
