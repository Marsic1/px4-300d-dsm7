#!/usr/bin/env python3
"""fat_grub.py - read/write files on the ARC1 FAT32 partition (/dev/synoboot1) of the
PX4-300D's internal DOM, without mounting it.  Run as root on DSM (python3).

Used for the two ARC tweaks that live on the FAT partition:
  * /boot/grub/grub.cfg : GRUB timeout 1 s, quiet ARC cmdline, SATA ARCBOOT preference
  * /user-config.yml    : bootipwait "0", cmdline loglevel "0"
and for any other file that ARC keeps on ARC1.

The FAT file is never modified in place: new clusters are allocated, the directory
entry and FSInfo are updated, the old chain is freed.  (The stock grub.cfg has only
1 byte of slack in its 5120-byte cluster chain, so growing it in place is impossible.)

Commands:
  info                       geometry, grub.cfg chain/slack, free clusters
  cat <fatpath>              print a file (e.g. /user-config.yml)
  write <fatpath> <localfile>  overwrite an existing file with the local file
  patch-quiet                GRUB timeout 5->1 and quiet ARC kernel cmdline (in place)
  patch-grub                 apply the SATA ARCBOOT patch to /boot/grub/grub.cfg
  apply-all                  patch-quiet + patch-grub in one write (what this NAS runs)
  set <localfile>            overwrite /boot/grub/grub.cfg with a local file (raw)
  selftest                   check both patch functions against the reference files

The SATA ARCBOOT patch (idempotent, safe to run twice):
  * inside the 'DSM Direct Mode' menuentry body: `search --set=root --label "ARC3"`
    (Direct Mode still needs zImage-dsm/initrd-dsm from the DOM)
  * at the very END of the file:
        insmod part_gpt
        if search --set=arcroot --label "ARCBOOT"; then
          if [ -s (${arcroot})/bzImage-arc -a -s (${arcroot})/initrd-arc ]; then
            set root=${arcroot}
          fi
        fi
    GRUB 2.12 on this BIOS does NOT autoload partition-map modules, hence insmod part_gpt.
    The root switch must come after every parse-time `if [ -s /zImage-dsm ... ]` check,
    otherwise the Arc Update/Recovery/Reinstall entries disappear from the menu.
    If the partition or files are missing the search fails, root stays ARC3 and the
    DOM is used: the stock slow path is the automatic fallback.
"""
import hashlib
import os
import struct
import sys

DEV = os.environ.get("PX4_ARC1_DEV", "/dev/synoboot1")
SECTOR = 512
GRUB_CFG = "/boot/grub/grub.cfg"

DIRECT_OLD = b"    menuentry 'DSM Direct Mode' ${menuentry_id_option} direct {\n      gfxmode\n"
DIRECT_NEW = DIRECT_OLD + b'      search --set=root --label "ARC3"\n'
ARCBOOT_BLOCK = (
    b"\n\n# ARCBOOT: prefer SATA-hosted ARC kernel/initrd, fall back to DOM\n"
    b"insmod part_gpt\n"
    b'if search --set=arcroot --label "ARCBOOT"; then\n'
    b"  if [ -s (${arcroot})/bzImage-arc -a -s (${arcroot})/initrd-arc ]; then\n"
    b"    set root=${arcroot}\n"
    b"  fi\n"
    b"fi\n"
)


def arcboot_patch(data):
    """Return (patched_bytes, status). Pure function; raises SystemExit on unknown layout."""
    if b"# ARCBOOT:" in data:
        return data, "already patched"
    if data.count(DIRECT_OLD) != 1:
        raise SystemExit("unexpected grub.cfg layout: DSM Direct Mode block not found")
    return data.replace(DIRECT_OLD, DIRECT_NEW) + ARCBOOT_BLOCK, "patched"

# Stock ARC 1.4.8 cmdline starts with serial-console tokens and uses intremap=off.
# Blanking the serial tokens (same byte length) + loglevel=0 keeps the ARC kernel
# phase quiet on the serial port; GRUB timeout 5 -> 1 removes 4 s of menu wait.
QUIET_OLD = (b'set ARC_CMDLINE="earlyprintk earlycon=uart8250,io,0x3f8,115200n8 '
             b'console=ttyS0,115200n8 root=/dev/ram rootwait intremap=off ')
QUIET_NEW = (b'set ARC_CMDLINE="' + b' ' * 71 + b'root=/dev/ram rootwait loglevel=0   ')
assert len(QUIET_OLD) == len(QUIET_NEW)


def quiet_patch(data):
    """Return (patched_bytes, status). Idempotent; same-length substitutions."""
    changes = []
    if b'set timeout="5"' in data:
        data = data.replace(b'set timeout="5"', b'set timeout="1"', 1)
        changes.append("timeout 5->1")
    if QUIET_OLD in data:
        data = data.replace(QUIET_OLD, QUIET_NEW, 1)
        changes.append("ARC_CMDLINE quiet")
    return data, ", ".join(changes) or "already quiet"


class Fat:
    def __init__(self, img):
        self.img = img
        bs = img[0:512]
        assert bs[510:512] == b"\x55\xaa", "no boot signature on " + DEV
        self.bps = struct.unpack_from("<H", bs, 11)[0]
        self.spc = bs[13]
        self.rsvd = struct.unpack_from("<H", bs, 14)[0]
        self.nfats = bs[16]
        self.totsec = struct.unpack_from("<I", bs, 32)[0] or struct.unpack_from("<H", bs, 19)[0]
        self.fatsz = struct.unpack_from("<I", bs, 36)[0]
        self.rootclus = struct.unpack_from("<I", bs, 44)[0]
        self.fsinfo = struct.unpack_from("<H", bs, 48)[0]
        assert self.fatsz != 0 and self.rootclus >= 2, "not FAT32"
        self.fat_off = self.rsvd * self.bps
        self.data_off = (self.rsvd + self.nfats * self.fatsz) * self.bps
        self.cb = self.spc * self.bps
        self.nclusters = (self.totsec - self.rsvd - self.nfats * self.fatsz) // self.spc
        self.maxclus = self.nclusters + 1
        assert len(img) >= self.data_off + (self.nclusters - 2) * self.cb, "image smaller than fs"

    def fat_get(self, c):
        return struct.unpack_from("<I", self.img, self.fat_off + c * 4)[0] & 0x0FFFFFFF

    def fat_set(self, c, v):
        for i in range(self.nfats):
            o = self.fat_off + i * self.fatsz * self.bps + c * 4
            old = struct.unpack_from("<I", self.img, o)[0]
            struct.pack_into("<I", self.img, o, (old & 0xF0000000) | (v & 0x0FFFFFFF))

    def chain(self, s):
        c = s
        out = []
        seen = set()
        while 2 <= c < 0x0FFFFFF8 and c not in seen:
            seen.add(c)
            out.append(c)
            c = self.fat_get(c)
        return out

    def coff(self, c):
        return self.data_off + (c - 2) * self.cb

    def read_file(self, s, size=None):
        b = bytearray()
        for x in self.chain(s):
            b += self.img[self.coff(x):self.coff(x) + self.cb]
        return bytes(b if size is None else b[:size])

    def dir_entries(self, cluster):
        data = self.read_file(cluster)
        base = self.coff(cluster)
        lfn = {}
        for i in range(0, len(data), 32):
            e = data[i:i + 32]
            if len(e) < 32 or e[0] == 0:
                break
            if e[11] == 0x0F:
                lfn[e[0] & 0x1F] = (e[1:11] + e[14:26] + e[28:32]).decode("utf-16-le", "replace")
                continue
            if e[0] == 0xE5:
                lfn = {}
                continue
            short = e[0:8].decode("ascii", "replace").strip()
            ext = e[8:11].decode("ascii", "replace").strip()
            full = (short + "." + ext) if ext else short
            if lfn:
                full = "".join(t for _, t in sorted(lfn.items())).split("\x00")[0]
            lfn = {}
            clus = (struct.unpack_from("<H", e, 20)[0] << 16) | struct.unpack_from("<H", e, 26)[0]
            size = struct.unpack_from("<I", e, 28)[0]
            yield base + i, full, e[11], clus, size

    def find(self, path):
        cur = self.rootclus
        hit = None
        for part in [p for p in path.split("/") if p]:
            hit = None
            for doff, n, a, c, s in self.dir_entries(cur):
                if n.upper() == part.upper():
                    hit = (doff, n, a, c, s)
                    break
            if not hit:
                raise KeyError(part)
            cur = hit[3]
        return hit

    def free_clusters(self):
        return [c for c in range(2, self.maxclus + 1) if self.fat_get(c) == 0]


def read_dev():
    with open(DEV, "rb") as f:
        return bytearray(f.read())


def write_dev(img):
    with open(DEV, "r+b") as f:
        f.write(img)


def write_file(fa, img, path, new):
    """Overwrite existing file `path` on the FAT image `img` (in place). Returns new chain."""
    off, name, attr, clus, size = fa.find(path)
    oldch = fa.chain(clus)
    need = (len(new) + fa.cb - 1) // fa.cb
    run = []
    start = None
    for c in range(2, fa.maxclus + 1):
        if fa.fat_get(c) == 0:
            run.append(c)
            if len(run) == need:
                start = run[0]
                break
        else:
            run = []
    if start is not None:
        newch = list(range(start, start + need))
    else:
        free = [c for c in range(2, fa.maxclus + 1) if fa.fat_get(c) == 0]
        if len(free) < need:
            raise SystemExit("not enough free clusters: need %d have %d" % (need, len(free)))
        newch = free[:need]
        print("WARN non-contiguous allocation")
    padded = new + b"\x00" * (need * fa.cb - len(new))
    for i, c in enumerate(newch):
        o = fa.coff(c)
        img[o:o + fa.cb] = padded[i * fa.cb:(i + 1) * fa.cb]
    for i, c in enumerate(newch):
        fa.fat_set(c, newch[i + 1] if i + 1 < len(newch) else 0x0FFFFFFF)
    for c in oldch:
        if c not in newch:
            fa.fat_set(c, 0)
    struct.pack_into("<H", img, off + 20, (newch[0] >> 16) & 0xFFFF)
    struct.pack_into("<H", img, off + 26, newch[0] & 0xFFFF)
    struct.pack_into("<I", img, off + 28, len(new))
    if fa.fsinfo and fa.fsinfo < fa.rsvd:
        foff = fa.fsinfo * fa.bps
        if (struct.unpack_from("<I", img, foff)[0] == 0x41615252
                and struct.unpack_from("<I", img, foff + 484)[0] == 0x61417272):
            freecnt = struct.unpack_from("<I", img, foff + 488)[0]
            if freecnt != 0xFFFFFFFF:
                struct.pack_into("<I", img, foff + 488, (freecnt + len(oldch) - need) & 0xFFFFFFFF)
    return newch


def cmd_info():
    fa = Fat(read_dev())
    print("bps=%d spc=%d cb=%d rsvd=%d nfats=%d fatsz=%d totsec=%d nclusters=%d rootclus=%d" % (
        fa.bps, fa.spc, fa.cb, fa.rsvd, fa.nfats, fa.fatsz, fa.totsec, fa.nclusters, fa.rootclus))
    off, name, attr, clus, size = fa.find(GRUB_CFG)
    ch = fa.chain(clus)
    data = fa.read_file(clus, size)
    print("grub.cfg size=%d chain=%d..%d (%d clusters, capacity %d, slack %d)" % (
        size, ch[0], ch[-1], len(ch), len(ch) * fa.cb, len(ch) * fa.cb - size))
    print("grub.cfg sha256=%s  ARCBOOT-patched=%s" % (
        hashlib.sha256(data).hexdigest(), b"# ARCBOOT:" in data))
    print("free_clusters=%d" % len(fa.free_clusters()))


def cmd_cat(path):
    fa = Fat(read_dev())
    off, name, attr, clus, size = fa.find(path)
    sys.stdout.write(fa.read_file(clus, size).decode("utf-8", "replace"))


def cmd_write(path, local):
    new = open(local, "rb").read()
    img = read_dev()
    fa = Fat(img)
    off, name, attr, clus, size = fa.find(path)
    old = fa.read_file(clus, size)
    newch = write_file(fa, img, path, new)
    write_dev(img)
    img2 = read_dev()
    fb = Fat(img2)
    off2, name2, attr2, clus2, size2 = fb.find(path)
    data2 = fb.read_file(clus2, size2)
    ok = data2 == new and fb.chain(clus2) == newch
    print("%s: %d -> %d bytes, chain %d..%d (%d clusters), sha256=%s verify=%s" % (
        path, size, len(new), newch[0], newch[-1], len(newch),
        hashlib.sha256(new).hexdigest(), "OK" if ok else "FAILED"))
    if not ok:
        sys.exit(2)


def _rewrite_grub(transform):
    img = read_dev()
    fa = Fat(img)
    off, name, attr, clus, size = fa.find(GRUB_CFG)
    old = fa.read_file(clus, size)
    new, status = transform(old)
    print("grub.cfg: %d bytes sha256=%s -> %s" % (size, hashlib.sha256(old).hexdigest(), status))
    if new == old:
        return
    newch = write_file(fa, img, GRUB_CFG, new)
    write_dev(img)
    img2 = read_dev()
    fb = Fat(img2)
    off2, name2, attr2, clus2, size2 = fb.find(GRUB_CFG)
    data2 = fb.read_file(clus2, size2)
    ok = data2 == new and fb.chain(clus2) == newch
    print("written: %d bytes chain %d..%d sha256=%s verify=%s" % (
        len(new), newch[0], newch[-1], hashlib.sha256(new).hexdigest(), "OK" if ok else "FAILED"))
    if not ok:
        sys.exit(2)


def cmd_patch_quiet():
    _rewrite_grub(quiet_patch)


def cmd_patch_grub():
    _rewrite_grub(arcboot_patch)


def cmd_apply_all():
    def both(d):
        d1, s1 = quiet_patch(d)
        d2, s2 = arcboot_patch(d1)
        return d2, "%s; %s" % (s1, s2)
    _rewrite_grub(both)


def cmd_selftest():
    here = os.path.dirname(os.path.abspath(__file__))
    cfgdir = os.path.join(here, "..", "..", "config")
    stock = open(os.path.join(cfgdir, "grub.cfg.arc148-stock"), "rb").read()
    quiet = open(os.path.join(cfgdir, "grub.cfg.arc148-quiet"), "rb").read()
    sata = open(os.path.join(cfgdir, "grub.cfg.arc148-sata-arcboot"), "rb").read()
    q, st = quiet_patch(stock)
    assert q == quiet, "quiet patch differs from reference (%d vs %d bytes)" % (len(q), len(quiet))
    assert quiet_patch(quiet) == (quiet, "already quiet")
    p, st2 = arcboot_patch(quiet)
    assert p == sata, "arcboot patch differs from reference (%d vs %d bytes)" % (len(p), len(sata))
    assert arcboot_patch(sata) == (sata, "already patched")
    print("selftest OK: stock %d -> quiet %d -> sata %d bytes, both idempotent" % (
        len(stock), len(quiet), len(sata)))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "info":
        cmd_info()
    elif cmd == "cat":
        cmd_cat(sys.argv[2])
    elif cmd == "write":
        cmd_write(sys.argv[2], sys.argv[3])
    elif cmd == "patch-quiet":
        cmd_patch_quiet()
    elif cmd == "patch-grub":
        cmd_patch_grub()
    elif cmd == "apply-all":
        cmd_apply_all()
    elif cmd == "set":
        cmd_write(GRUB_CFG, sys.argv[2])
    elif cmd == "selftest":
        cmd_selftest()
    else:
        print(__doc__)
        sys.exit(1)
