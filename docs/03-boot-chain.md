# 03 — Boot chain: ARCBOOT on SATA, grub.cfg patch, serial recovery

## Why the loader was slow, and what changed

On the PX4-300D the BIOS boots from USB in a slow legacy path. ARC 1.4.8's GRUB reads its
kernel (7 MB) and initramfs (121 MB) from the FAT/ext partition of the USB DOM: measured
~112 s from selecting the menu entry to "Booting...". The same files read from a SATA disk by
GRUB's `ext2` driver take **~3.0 s**:

```
Loading Arc Kernel      0.2–0.4 s
Loading Arc Initramfs   2.4–2.6 s
Booting...              ~3.0 s total   (serial log, 115200 baud)
```

The rest of the boot is unchanged (ARC initrd ~63 s, DSM kernel ~65 s, DSM userspace ~70 s;
reboot → SSH ≈ 202–206 s).

## Layout

- GPT partition **4** of `/dev/sata1` (created in the free gap 9176832s–9437183s between
  partition 2 swap and partition 3 data; 260352 sectors ≈ 127 MiB; outside md0/md1/md2).
- ext2, 4 KiB blocks, label **ARCBOOT**, 32544 blocks, 256 inodes, 31366 used.
- `/bzImage-arc` (7,033,856 B, sha256 `67c8dc90…`) and `/initrd-arc` (121,215,414 B, sha256
  `3d23d1bd…`) — byte-identical copies of the files in ARC3 on the DOM.
- GRUB on ARC1 (FAT32, `(hd0,msdos1)`) is GRUB 2.12 i386-pc with `part_gpt.mod`, `ext2.mod`,
  `search.mod`, `search_label.mod`, `msdos.mod` in `/boot/grub/i386-pc/`. There is **no**
  `xhci.mod` (that is why the front USB 3 port cannot be used).

GRUB's device map in this setup: `hd0` = the booted USB device (DOM or stick), `hd1` =
sata1, `hd2` = sata2, `hd3` = sata3, `hd4` = sata4. `search --label ARC3` → `hd0,msdos3`;
`search --label ARCBOOT` → `hd1,gpt4`.

## The grub.cfg patch

Stock ARC 1.4.8 `grub.cfg` (5119 bytes, `config/grub.cfg.arc148-stock`) has menu entries that
load `/zImage-dsm` + `/initrd-dsm` (DSM Direct Mode / Recovery / Reinstall) or
`/bzImage-arc` + `/initrd-arc` (Arc DSM Mode etc.) relative to `$root`, which GRUB sets to
the ARC1 partition at startup (`set root=(hd0,msdos1)` / search by label ARC1).

`fat_grub.py apply-all` makes three edits:

1. **Quiet boot** (`patch-quiet`, same length, 5119 bytes):
   - `set timeout="5"` → `set timeout="1"`
   - `ARC_CMDLINE` loses `earlyprintk earlycon=uart8250,io,0x3f8,115200n8 console=ttyS0,115200n8`
     and gets `loglevel=0`: the replacement is `set ARC_CMDLINE="` + 71 spaces + the rest, so
     the line length is unchanged and the leading 71 characters are simply blanked. Result:
     no kernel log on the serial console and on the (absent) VGA, faster boot.
2. **Direct Mode root** (`patch-grub`): inside `menuentry 'DSM Direct Mode' … direct {`,
   right after `gfxmode`, insert `search --set=root --label "ARC3"`. The direct-boot entry
   jumps into the DSM kernel on ARC3 by path; pinning `$root` keeps that working when `$root`
   has been moved to ARCBOOT.
3. **Prefer ARCBOOT** — appended at the **very end** of the file (5395 bytes):

   ```
   # ARCBOOT: prefer SATA-hosted ARC kernel/initrd, fall back to DOM
   insmod part_gpt
   if search --set=arcroot --label "ARCBOOT"; then
     if [ -s (${arcroot})/bzImage-arc -a -s (${arcroot})/initrd-arc ]; then
       set root=${arcroot}
     fi
   fi
   ```

   - `insmod part_gpt` is **required**: GRUB does not autoload partition-map modules. Without
     it `search --label ARCBOOT` fails with `error: no such device: ARCBOOT.` and
     `(hd1,gpt4)` does not exist.
   - It is a **runtime** block, not parse-time: GRUB executes it after the menu file has been
     parsed and before the chosen entry runs. Putting it earlier (before the
     `if [ -s /zImage-dsm -a -s /initrd-dsm ]` / `if [ -e /automated ]` checks) changes
     `$root` during parsing and makes the Update / Recovery / Reinstall entries disappear.
   - If ARCBOOT is absent, empty or unreadable, `$root` stays ARC3 → the DOM's ARC3 files are
     used. Both copies are identical, so the machine boots either way.

Resulting file: 5395 bytes, sha256
`e3970cccb8a38460c3e1874ad31ba7b0ead0a12a2f9e2702619fcfaa645916e3`
(`config/grub.cfg.arc148-sata-arcboot`).

### How `fat_grub.py` edits the FAT without mounting

DSM cannot mount the ARC1 vfat partition (and mounting it rw is risky). `fat_grub.py` reads
the 50 MiB partition image, parses the FAT32 BPB, directory entries (with LFN), FAT and FSInfo
itself, and when writing a file:

- allocates a contiguous free cluster run (or any free clusters),
- writes the data to those clusters,
- updates **all** FAT copies, the 8.3 dir entry (first cluster hi/lo, size) and the FSInfo
  free count,
- frees the old cluster chain,
- writes the whole 50 MiB back to the device and prints the new sha256/size.

Commands (`PX4_ARC1_DEV` overrides the default `/dev/synoboot1`):

```sh
python3 fat_grub.py info                 # BPB, grub.cfg size/chain/sha, free clusters
python3 fat_grub.py cat /grub.cfg        # print a file
python3 fat_grub.py selftest             # patch logic on config/grub.cfg.arc148-* (no device)
python3 fat_grub.py patch-quiet          # timeout 1 + quiet ARC_CMDLINE
python3 fat_grub.py patch-grub           # ARC3 root in Direct Mode + ARCBOOT block at end
python3 fat_grub.py apply-all            # both, idempotent
python3 fat_grub.py set grub.cfg.new     # replace /grub.cfg with a local file
python3 fat_grub.py write /user-config.yml local.yml
```

Idempotency: running `apply-all` on the patched file prints "already quiet; already patched"
and does not rewrite.

**Important:** `fat_grub.py` patches whichever ARC1 device is given (`/dev/synoboot1` by
default). Booted from the DOM that is the DOM's ARC1 — correct. If you boot from the ARC stick
and want the DOM patched, pass `PX4_ARC1_DEV=/dev/usb1p1`. Since `dom-write.py` copies ARC1
verbatim, the usual order is: write the DOM first, boot from it, then patch.

## Serial console

The mainboard `SERIAL_B` header (115200 8N1, 3.3 V TTL) carries the BIOS POST, GRUB (both menu
and `grub>` CLI), the ARC initramfs and the DSM kernel console (`console=ttyS0,115200n8` is in
the ARC cmdline; with `loglevel=0` the kernel is quiet on it). **How to wire the adapter and
open a terminal is in [`07-serial-console.md`](07-serial-console.md).** Opening the port resets
an Arduino/USB-TTL adapter, so start the logger before powering/rebooting the NAS.

PC helpers (`scripts/pc/`, env `PX4_SERIAL_PORT` default COM7):

```sh
python serial_daemon.py     # owns the port, appends to serial.log, watches cmd.txt
python reboot_watch.py      # reboots over SSH, prints markers + SSH auth time
python grub_ctl.py catch    # spams 'c' at "GNU GRUB" to get the grub> prompt
python grub_ctl.py cmd "help"
```

`serial_daemon.py` sends anything written to `cmd.txt`; prefix with `SLOW:<ms>:<text>` to
send byte-by-byte with a delay (GRUB's serial driver drops characters sent at full speed —
use 20–40 ms/char). `grub_ctl.py` does that for you.

Boot marker reference (what a healthy serial log looks like):

```
GNU GRUB  version 2.12
… menu …
Loading Arc Kernel ...              <- from ARCBOOT ~0.2–0.4 s after Enter
Loading Arc Initramfs ...           <- ~2.4–2.6 s
Booting...
… (ARC initrd, quiet) …
Linux version 4.4.302+ … kexecboot  <- DSM kernel
… (quiet) …
login:
```

## Recovery

### A. NAS does not boot DSM, but GRUB appears

1. At the GRUB menu press `c` (or `grub_ctl.py catch`) for the `grub>` prompt.
2. Check what GRUB sees:

   ```
   insmod part_gpt
   insmod ext2
   ls                                   # (hd0) (hd0,msdos1) (hd0,msdos2) (hd0,msdos3) (hd1) (hd1,gpt1)…(hd1,gpt4)
   search --label ARC3                  # -> hd0,msdos3
   search --label ARCBOOT               # -> hd1,gpt4
   ls (hd1,gpt4)/                      # bzImage-arc initrd-arc
   ```

3. Boot ARC from the DOM manually (ARC3 on `(hd0,msdos3)`):

   ```
   set root=(hd0,msdos3)
   linux /bzImage-arc root=/dev/ram rootwait loglevel=0 amd_iommu_intr=legacy net.ifnames=0 panic=5 split_lock_detect=off pcie_aspm=off intel_pstate=disable amd_pstate=disable nox2apic nomodeset force_arc
   initrd /initrd-arc
   boot
   ```

   (If ARC3 is the stick, adjust the device.) ARC then boots into **Config Mode** (or DSM
   mode, depending on `force_arc`/config), where `http://<ip>:7080` is available.

4. From the GRUB CLI you can also boot the stock DSM directly with
   `linux (hd0,msdos3)/zImage-dsm <cmdline from /proc/cmdline>` + `initrd (hd0,msdos3)/initrd-dsm`
   if the loader is broken but DSM is intact.

### B. Loader broken (GRUB does not even start)

Boot from the ARC USB stick (ARC 1.4.8-microcode). The stick still has the full ARC3, so DSM 7
starts from it. From there:

- fix the DOM: re-run `build-arc3.sh` + `dom-write.py` (step 3 of `02-reproduce.md`),
- fix grub.cfg: `fat_grub.py apply-all` (on the DOM: `PX4_ARC1_DEV=/dev/usb1p1` while booted
  from the stick),
- or restore the stock GRUB config: `fat_grub.py set config/grub.cfg.arc148-stock` (then
  re-apply the patches).

### C. ARC Config Mode over SSH

The ARC initramfs also runs an SSH server (root / `arc`) on the configured IP; from there
`/mnt/p1`, `/mnt/p2`, `/mnt/p3` are ARC1/ARC2/ARC3 and `grub-editenv`, `kexec`, `strace`,
`python3.11` are available. Useful when the web UI on port 7080 is not reachable.

### D. ARCBOOT lost (disk replaced / partition deleted)

Nothing to do for booting: GRUB falls back to the DOM's ARC3. To restore the fast path run
`mk-arcboot.sh` + `populate-arcboot.sh` again on the new disk (or on sata2/sata3 and add
another `search --label ARCBOOT` — only one partition should carry the label, so if you put it
on a different disk use a different label and adapt the grub block).

## Testing the fallback

Optional, on a machine with serial access: rename the files on ARCBOOT temporarily
(`debugfs -w -R "rm /bzImage-arc" /dev/sata1p4`) and reboot. GRUB should show no error and
load from the DOM (boot takes ~112 s longer). Restore with `populate-arcboot.sh` (`FORCE=1`
is not needed if the label is intact — the script sees the hash mismatch and asks for
`FORCE=1`; use it).

## Why not other speed-ups

- **USB stick instead of DOM**: tested; the stick was not faster than the DOM through the
  BIOS USB path (both limited by the legacy USB read path and the 121 MB initrd). Moving the
  files to SATA is what actually fixed it.
- **Smaller initrd-arc**: not easily possible (ARC builds it); 121 MB is the bulk of the load.
- **`directboot: true`**: boots the DSM kernel straight from GRUB without the ARC initrd
  (would save ~63 s), but it skips ARC's module/firmware setup and kexec path; kept `false`
  because the ARC initrd is what makes the DS423+ platform (NICs, SATA mapping, synobios)
  work on this board.
- **Front USB 3.0 port**: FL1100 xHCI has no GRUB `xhci.mod` and the BIOS does not boot from
  it.
