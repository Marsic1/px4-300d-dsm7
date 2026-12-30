#!/bin/sh
# populate-arcboot.sh - create the ARCBOOT ext2 filesystem (label ARCBOOT) on the
# partition made by mk-arcboot.sh and copy bzImage-arc + initrd-arc into it from ARC3
# on the DOM (/dev/synoboot3).  Nothing is mounted: the two files are extracted with
# debugfs into a temp dir and the filesystem is written with mke2fs -d.
# Run as root on DSM after mk-arcboot.sh.
# Usage: populate-arcboot.sh [/dev/sata1p4] [src=/dev/synoboot3]
#        FORCE=1 populate-arcboot.sh ...   reformat an existing ARCBOOT partition
set -e
PART="${1:-/dev/sata1p4}"
SRC="${2:-/dev/synoboot3}"
[ "$(id -u)" = 0 ] || { echo "populate-arcboot.sh: run as root" >&2; exit 1; }
[ -b "$PART" ] || { echo "no such partition: $PART (run mk-arcboot.sh first)" >&2; exit 1; }
[ -b "$SRC" ] || { echo "no such ARC3 device: $SRC" >&2; exit 1; }

TMP=$(mktemp -d "${TMPDIR:-/tmp}/arcboot.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/root"
for f in bzImage-arc initrd-arc; do
    debugfs -R "dump /$f $TMP/root/$f" "$SRC" >/dev/null 2>&1 || true
    [ -s "$TMP/root/$f" ] || { echo "cannot extract /$f from $SRC" >&2; exit 1; }
    SRC_SHA=$(sha256sum "$TMP/root/$f" | cut -d' ' -f1)
    echo "source /$f  $(wc -c < "$TMP/root/$f") bytes  sha256 $SRC_SHA"
    eval "SHA_$(echo "$f" | tr -c 'a-zA-Z0-9' '_')=$SRC_SHA"
done

EXISTING=""
if debugfs -R "stats" "$PART" >/dev/null 2>&1; then
    EXISTING=$(debugfs -R "stats" "$PART" 2>/dev/null | sed -n 's/^Filesystem volume name:[[:space:]]*//p')
fi
if [ "$EXISTING" = "ARCBOOT" ] && [ "${FORCE:-0}" != "1" ]; then
    echo "$PART already holds an ARCBOOT filesystem; verifying contents"
    OK=1
    for f in bzImage-arc initrd-arc; do
        cur=$(debugfs -R "cat /$f" "$PART" 2>/dev/null | sha256sum | cut -d' ' -f1)
        eval "want=\$SHA_$(echo "$f" | tr -c 'a-zA-Z0-9' '_')"
        echo "  /$f sha256 $cur"
        [ "$cur" = "$want" ] || OK=0
    done
    if [ "$OK" = 1 ]; then
        echo "ARCBOOT already populated and up to date: $PART"
        exit 0
    fi
    echo "$PART is ARCBOOT but files differ; re-run with FORCE=1 to reformat" >&2
    exit 1
fi

echo "formatting $PART (ext2, 4 KiB blocks, label ARCBOOT)"
mke2fs -t ext2 -b 4096 -L ARCBOOT -m 0 -N 256 -F -d "$TMP/root" "$PART" >/dev/null
sync
for f in bzImage-arc initrd-arc; do
    cur=$(debugfs -R "cat /$f" "$PART" 2>/dev/null | sha256sum | cut -d' ' -f1)
    eval "want=\$SHA_$(echo "$f" | tr -c 'a-zA-Z0-9' '_')"
    echo "  written /$f sha256 $cur"
    [ "$cur" = "$want" ] || { echo "HASH MISMATCH for $f" >&2; exit 1; }
done
e2fsck -fn "$PART" | tail -2
echo "ARCBOOT populated: $PART"
