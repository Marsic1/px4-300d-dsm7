#!/usr/bin/env python3
"""dom-write.py - write the minified ARC image to the internal 956 MiB DOM.

Run as root ON DSM (ARC boots from the external stick at this point; the stick is
/dev/synoboot, the internal DOM is /dev/usb1).

Layout written (512-byte sectors):
  MBR + ARC1 (50 MiB FAT32) + ARC2 (50 MiB ext4) : first 206848 sectors copied
                                                    verbatim from the ARC stick
  ARC3 (ext4, label ARC3, same UUID as the stick) : image built by build-arc3.sh
MBR partition 3 size is patched to cover the smaller ARC3 (854 MiB = 1748992 sectors
for a 854 MiB image).  The DOM is 978944 KiB = 956 MiB, so 2048+102400+102400+1748992
sectors fit exactly.

Usage: dom-write.py <arc3.img> [--src /dev/synoboot] [--dst /dev/usb1] [--dry-run]
"""
import argparse
import os
import struct
import sys

HEAD_SECTORS = 206848          # MBR + p1 (50 MiB) + p2 (50 MiB)
CHUNK = 4 * 1024 * 1024


def copy_range(dst_fd, dst_off, src_fd, length, label):
    done = 0
    while done < length:
        n = min(CHUNK, length - done)
        data = os.pread(src_fd, n, done)
        if not data:
            raise SystemExit("%s: short read at %d" % (label, done))
        os.pwrite(dst_fd, data, dst_off + done)
        done += len(data)
        if done % (128 * CHUNK) == 0:
            print("  %s: %d MiB" % (label, done // (1024 * 1024)), flush=True)
    print("  %s: %d MiB done" % (label, done // (1024 * 1024)), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("arc3_img")
    ap.add_argument("--src", default="/dev/synoboot")
    ap.add_argument("--dst", default="/dev/usb1")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    img_size = os.path.getsize(a.arc3_img)
    # partition size: round the image up to whole MiB (2048 sectors)
    arc3_sectors = ((img_size + 511) // 512 + 2047) // 2048 * 2048
    total = HEAD_SECTORS + arc3_sectors
    print("arc3 image: %d bytes -> %d sectors; DOM needs %d sectors (%.1f MiB)" % (
        img_size, arc3_sectors, total, total * 512 / 1048576.0))
    dst_size = os.stat(a.dst).st_size if not a.dry_run else None
    if dst_size is not None and total * 512 > dst_size:
        raise SystemExit("image does not fit: DOM is %d bytes" % dst_size)
    if a.dry_run:
        print("dry run: nothing written")
        return

    src = os.open(a.src, os.O_RDONLY)
    dst = os.open(a.dst, os.O_RDWR)
    img = os.open(a.arc3_img, os.O_RDONLY)

    print("1) copy MBR + ARC1 + ARC2 from the ARC stick")
    copy_range(dst, 0, src, HEAD_SECTORS * 512, "head")

    print("2) patch MBR partition 3 size")
    mbr = bytearray(os.pread(dst, 512, 0))
    assert mbr[510:512] == b"\x55\xaa", "bad MBR signature"
    ent = 446 + 2 * 16
    old_size = struct.unpack("<I", mbr[ent + 12:ent + 16])[0]
    struct.pack_into("<I", mbr, ent + 12, arc3_sectors)
    os.pwrite(dst, bytes(mbr), 0)
    print("   p3 size %d -> %d sectors" % (old_size, arc3_sectors))

    print("3) write ARC3 image")
    copy_range(dst, HEAD_SECTORS * 512, img, img_size, "arc3")
    os.fsync(dst)

    print("4) verify")
    mbr = os.pread(dst, 512, 0)
    for i in range(3):
        e = mbr[446 + i * 16:446 + (i + 1) * 16]
        lba, size = struct.unpack("<II", e[8:16])
        print("   p%d: type=0x%02x lba=%d sectors=%d" % (i + 1, e[4], lba, size))
    sb = os.pread(dst, 1024, HEAD_SECTORS * 512 + 1024)
    blocks = struct.unpack("<I", sb[4:8])[0]
    magic = struct.unpack("<H", sb[56:58])[0]
    label = sb[120:136].split(b"\x00")[0]
    print("   ARC3 superblock: magic=0x%04x blocks=%d label=%s" % (magic, blocks, label.decode()))
    os.close(img)
    os.close(src)
    os.close(dst)
    print("OK")


if __name__ == "__main__":
    main()
