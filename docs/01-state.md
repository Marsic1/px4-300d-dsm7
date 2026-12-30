# 01 — Exact end state (facts, invariants, checklist)

Everything in this document was read back from the working NAS on 2026-12-30 (DSM
7.2.2-72806 Update 11, ARC 1.4.8-microcode, model DS423+). Use it as the reference for
"is the machine in the state the repo describes?".

## 1. Boot chain

```
BIOS (boot order: internal DOM first, ARC USB stick second)
  │  GRUB 2.12 i386-pc from the FAT partition ARC1 (msdos1) of the booted device
  │  grub.cfg (quiet, 5395 bytes):
  │    insmod part_gpt
  │    search --set=arcroot --label "ARCBOOT"     <- SATA disk 1, GPT partition 4
  │    if bzImage-arc and initrd-arc exist there: root = ARCBOOT
  │    else: root stays ARC3 (DOM)                <- automatic fallback
  │  loads  (ARCBOOT)/bzImage-arc + (ARCBOOT)/initrd-arc       ~3 s  (DOM: ~112 s)
  ▼
ARC kernel 6.6.68 + ARC initramfs (runs from RAM, root=/dev/ram)
  │  reads ARC1 user-config.yml, ARC3 (modules/lkms/zImage-dsm/initrd-dsm)
  │  loads DSM kernel 4.4.302+ from zImage-dsm and initrd-dsm, kexecs it
  ▼
DSM kernel + initrd -> md0 root -> userspace
  │  px4-lcd.service (sysinit.target, before multi-user) draws the boot splash
  │  and grabs the ACPI power key very early
  ▼
DSM 7.2.2 (DS423+), services and packages, web UI
```

Both loader sources lead to the same DSM install: the ARCBOOT files are exact copies of the
ones in ARC3 on the DOM (same sha256), so if the ARCBOOT partition is missing, corrupt or on
a replaced disk, GRUB simply uses the DOM.

## 2. Disks and partitions

### Internal DOM — 956 MiB (978944 KiB), `/dev/synoboot` when booted from SATA

| Part | Device | Size | FS | Label | Notes |
|---|---|---|---|---|---|
| 1 | `synoboot1` | 50 MiB (102400 sectors, LBA 2048) | FAT32 | `ARC1` | GRUB, `grub.cfg`, `user-config.yml`, `cmdline.yml`, ARC1 configs. **Never mount it** on DSM (vfat mount fails / no need): edit with `scripts/nas/fat_grub.py`. ~69k free clusters. |
| 2 | `synoboot2` | 50 MiB (102400 sectors, LBA 104448) | ext4 | — | `zImage` (3,455,024 B), `rd.gz` (7,924,572 B), `grub_cksum.syno`, `GRUB_VER`, `machine.key`, `model.dtb`, `@tmp`, `@eaDir` |
| 3 | `synoboot3` | 854 MiB (1748992 sectors, LBA 206848) | ext4 | `ARC3` | Rebuilt from the stock 1947 MiB partition. UUID `0433968f-3df0-46d3-83cb-c7baddc01ea7` (must stay the same: ARC/GRUB find it by label, DSM/ARC by UUID). 218624 blocks of 4 KiB, 54656 inodes, ~98800 free blocks (~386 MiB). |

MBR partition 3 size was patched from the stock 3987456 sectors to 1748992 sectors by
`dom-write.py`. The first 206848 sectors (MBR + ARC1 + ARC2) are a verbatim copy of the ARC
stick.

ARC3 contents after minification (195 files):

```
bzImage-arc        7,033,856 B   sha256 67c8dc90d733134cc81194fab0b81936673ca5e14f548599a430ad357e723766
initrd-arc       121,215,414 B   sha256 3d23d1bdda3282004009023f07022910c41b202616a4fd877887da7bd715f9eb
zImage-dsm        15,859,712 B   (DSM kernel, written by ARC at install time)
initrd-dsm       183,476,736 B   UNCOMPRESSED DSM initrd - never gzip it, see "Do not"
modules/          geminilake-4.4.302.tgz (11,000,469 B), firmware.tgz (36,812,640 B), VERSION
lkms/             rp-geminilake-4.4.302-{dev,prod,test}.ko.gz, VERSION
addons/ (46 dirs), configs/, custom/, patches/, users/, ssh/ (sshd_config, moduli, ssh_config)
```

Removed from ARC3 by `build-arc3.sh`: every other platform's module tarball (epyc7002, …),
`.bash_history`, generated SSH host keys, `lost+found`.

### SATA disk 1 (`/dev/sata1`, member of md0/md1/md2, DSM standard partition layout)

```
p1  2048s   – 4982527s   ext4         raid (DSM system partition, md0)
p2  4982528s– 9176831s   linux-swap   raid (4 GiB swap)
p4  9176832s– 9437183s   ext2         ARCBOOT   <- created by mk-arcboot.sh, 260352 sectors (~127 MiB)
p3  9437184s– 5860328351s  (no fs)    raid (data partition)
free 5860328352s–5860533134s (tail, unused)
```

ARCBOOT is **outside** all RAID arrays: `mdadm`/DSM ignore it, and it survives DSM updates.
Filesystem: ext2, 4 KiB blocks, label `ARCBOOT`, 32544 blocks, 256 inodes, 31366 blocks used:

```
/bzImage-arc   7,033,856 B     (same sha256 as ARC3)
/initrd-arc  121,215,414 B     (same sha256 as ARC3)
```

Disks 2 and 3 have the identical free gap (9176832s–9437183s) if you want a second copy:
`sh scripts/nas/mk-arcboot.sh /dev/sata2` etc. (then add a second `search` in grub.cfg).

Device names while booted from the SATA ARCBOOT copy: DOM = `/dev/synoboot`,
partitions `synoboot1..3`. While booted from the **ARC USB stick**: the stick is
`/dev/synoboot` and the internal DOM is `/dev/usb1` — that is the layout used by
`dom-write.py` (defaults `--src /dev/synoboot --dst /dev/usb1`). Always confirm with
`blockdev --getsize64` before writing.

## 3. ARC1 configuration (`/dev/synoboot1`)

`/grub.cfg` — 5395 bytes, sha256 `e3970cccb8a38460c3e1874ad31ba7b0ead0a12a2f9e2702619fcfaa645916e3`
(see `config/grub.cfg.arc148-sata-arcboot`). Differences from stock ARC 1.4.8 (`config/grub.cfg.arc148-stock`):

1. quiet patch (`fat_grub.py patch-quiet`):
   - `set timeout="5"` → `set timeout="1"`
   - `set ARC_CMDLINE="earlyprintk earlycon=uart8250,io,0x3f8,115200n8 console=ttyS0,115200n8 root=/dev/ram rootwait …"`
     → `set ARC_CMDLINE="` + 71 spaces + `root=/dev/ram rootwait loglevel=0   …` (same byte length;
     the leading 71 characters are blanked, not removed)
2. ARCBOOT patch (`fat_grub.py patch-grub`):
   - inside the `DSM Direct Mode` menuentry, right after `gfxmode`:
     `search --set=root --label "ARC3"`
   - appended at the very end of the file:

     ```
     # ARCBOOT: prefer SATA-hosted ARC kernel/initrd, fall back to DOM
     insmod part_gpt
     if search --set=arcroot --label "ARCBOOT"; then
       if [ -s (${arcroot})/bzImage-arc -a -s (${arcroot})/initrd-arc ]; then
         set root=${arcroot}
       fi
     fi
     ```

   The block **must stay at the end**: earlier in the file it would break the parse-time
   checks `if [ -s /zImage-dsm … ]` / `if [ -e /automated ]` and hide the Update / Recovery /
   Reinstall menu entries. `fat_grub.py` handles the position and is idempotent.

`/user-config.yml` — ARC 1.4.8 config, see `config/arc/user-config.yml.example` (only `sn`,
`eth0`, `eth1` differ per unit). Key values:

```
arc: {version: 1.4.8, mode: dsm, branch: microcode}   model: DS423+   platform: geminilake
productver: 7.2   buildnum: 72806   lkm: prod
bootipwait: "0"   directboot: "false"   kernelload: power
cmdline: {loglevel: "0"}   modblacklist: evbug,cdc_ether
device: {nic: 2, satacontroller: 1, satadrives: 4, harddrives: 4, usbdrives: 2, drives: 6}
satadom: "2"   vid: 0x090c   pid: 0x1000   keymap: it
```

ARC regenerates `/cmdline.yml` from this at every boot. Resulting DSM `/proc/cmdline`:

```
syno_hw_version=DS423+ nox2apic console=ttyS0,115200n8 consoleblank=600 netif_num=2 noefi
earlycon=uart8250,io,0x3f8,115200n8 mac2=… mac1=… sn=… modprobe.blacklist=evbug,cdc_ether,mpt3sas
pcie_aspm=off rootwait HddHotplug=1 skip_vender_mac_interfaces=0,1,2,3,4,5,6,7 intel_iommu=igfx_off
panic=5 vender_format_version=2 root=/dev/md0 syno_ttyS1=serial,0x2f8 syno_ttyS0=serial,0x3f8
governor=performance kexecboot
```

(`kexecboot` at the end means the kernel was kexec'd by the ARC initrd.)

## 4. Files installed on DSM

| Path | Source in repo | Purpose |
|---|---|---|
| `/usr/local/lcd/lcd_ui.py` | `lcd/lcd_ui.py` | LCD UI daemon (52877 B) |
| `/usr/local/lcd/port_backend.py` | `lcd/port_backend.py` | ST7565R over ICH9 GPIO via `/dev/port` |
| `/usr/local/lcd/px4_backlight.py` | `lcd/px4_backlight.py` | F71808E GPIO30–32 backlight |
| `/usr/local/lcd/pylibs/` | unpacked `lcd/dist/pillow-…whl` | Pillow 10.4.0 for Python 3.8 |
| `/usr/local/lcd/settings.json` | created by the UI | `{"dim_after": 0, "off_after": 600, "rotate": 0, "night_clock": true}` |
| `/usr/local/lcd/display_state` | created by the UI | `<mode> <last_on>`, e.g. `auto auto` |
| `/etc/systemd/system/px4-lcd.service` | `systemd/px4-lcd.service` | enabled in `sysinit.target.wants` |
| `/usr/local/bin/darkmode-boot-guard.sh` | `systemd/darkmode-boot-guard.sh` | dark-mode rebuild guard |
| `/etc/systemd/system/pkgctl-dsm-dark-mode.service.d/override.conf` | `systemd/darkmode-override.conf` | wires the guard into the package |
| `/etc/systemd/system/pkg-SynologyApplicationService-notification_send.service.d/override.conf` | `systemd/sas-notification_send-override.conf` | keeps SAS notification working without QuickConnect running |
| `/usr/local/tailscale/{tailscale,tailscaled}` + state | not in repo (download) | Tailscale 1.106.6 static binaries |
| `/etc/systemd/system/tailscaled.service` | `systemd/tailscaled.service` | enabled in `multi-user.target.wants` |

## 5. DSM packages / settings

- Installed packages (from `/var/packages`): FileStation, Node.js_v20, Node.js_v26,
  OAuthService, **QuickConnect** (installed but **stopped**), SMBService, SecureSignIn,
  StorageManager, SynoFinder, SynologyApplicationService, SynologyDrive, SynologyPhotos,
  UniversalViewer, dsm-dark-mode.
- Uninstalled to save RAM/CPU: ScsiTarget, HybridShare, ActiveInsight, SupportService, Python2.
- QuickConnect is reinstalled and stopped because `libsynorelayd.so.7` (needed by
  SynologyApplicationService) ships with it. Do not remove it again.
- `dsm-dark-mode` (SynoCommunity) is installed; its start/stop is replaced by the guard so it
  does not rebuild its stylesheet on every boot. Status file says `{"state":"ok",…}`.
- Tailscale node agent: `--state=/usr/local/tailscale/tailscaled.state
  --socket=/run/tailscale/tailscaled.sock --port=41641`; CLI:
  `/usr/local/tailscale/tailscale --socket=/run/tailscale/tailscaled.sock status`.

## 6. Measured timings (Atom D525, SATA HDD array)

| What | Before | After |
|---|---|---|
| GRUB loading ARC kernel + initrd (from DOM via BIOS USB) | ~112 s | **~3.0 s** from ARCBOOT on SATA |
| ARC initrd → DSM kernel kexec | ~63 s | ~63 s (unchanged) |
| DSM kernel → SSH login | ~65 s | ~65 s |
| reboot → SSH auth (total) | ~375–398 s to web | **~202–206 s** |
| Boot CPU hog | darkgen 90–100 % of one core for ~3.5 min every boot | skipped when nothing changed |

## 7. Verification checklist

Run on the NAS as root: `sh scripts/nas/verify-state.sh` (needs `fat_grub.py` next to it for
the grub.cfg section). Expected highlights:

- `uname -a` → `4.4.302+ … synology_geminilake_423+`
- `/proc/cmdline` contains `syno_hw_version=DS423+` and ends with `kexecboot`
- `/dev/sata1p4` → `4:9176832s:9437183s:260352s:ext2:ARCBOOT:;`, `volume name: ARCBOOT`,
  `Block count: 32544`, `bzImage-arc` 7033856 and `initrd-arc` 121215414
- `/dev/synoboot3` → `volume name: ARC3`, `UUID: 0433968f-3df0-46d3-83cb-c7baddc01ea7`,
  `Block count: 218624`, `Free blocks: ~98800`, modules/lkms only geminilake
- `fat_grub.py info` → `grub.cfg size=5395 … ARCBOOT-patched=True`,
  sha256 `e3970ccc…`
- `systemctl is-active px4-lcd` → `active`; journal has `power key grabbed:
  /dev/input/event0, /dev/input/event1`; `settings.json` exists
- `systemctl is-active tailscaled pkgctl-dsm-dark-mode pkgctl-SynologyApplicationService` → all `active`
- `systemctl show -p ExecStart pkgctl-dsm-dark-mode.service` → `darkmode-boot-guard.sh`
- `guard.stamp` exists, `status.json` shows `"state":"ok"`

## 8. Invariants and "do not" list

- **Do not gzip `initrd-dsm`** on ARC3. ARC has `rd-compressed: "false"`; a gzipped DSM
  initrd panics with `RAMDISK: EOF while reading compressed data`. Keep it uncompressed.
- **Do not change the ARC3 label or UUID**; both are looked up at boot. `build-arc3.sh`
  copies both from the source partition.
- **Do not upgrade ARC beyond 1.4.8-microcode** on this board (1.5.x+ fails/hangs at model
  selection on PX4-300D). If you must reflash, use 1.4.8-microcode and the same DS423+ config.
- **Do not mount ARC1** on DSM to edit `grub.cfg` (vfat mount fails on this kernel and a
  mounted FAT can be corrupted by an unclean shutdown). Use `fat_grub.py` (writes new
  clusters, updates both FATs, dir entry and FSInfo, verifies).
- **GRUB does not autoload partition maps**: any `search --label` on a GPT disk needs
  `insmod part_gpt` first (already in the appended block). Without it `search` fails with
  `no such device` and the boot silently stays on the DOM.
- **Keep the ARCBOOT block at the end of `grub.cfg`**; do not move it above the menu entries.
- **The power-button grab lives in `lcd_ui.py`** (`EVIOCGRAB` on both "Power Button" evdev
  devices). If the service dies, the kernel releases the grab and stock DSM/acpid behaviour
  returns: the button shuts the NAS down immediately without asking.
- **Do not remove QuickConnect** (installed + stopped is required for `libsynorelayd.so.7`).
- **`/tmp` is a tmpfs** (≈980 MiB) wiped on reboot: scripts uploaded there disappear; the
  ARC3 build/extract needs ~450 MiB, so put output images on `/volume1`.
- **`dsm-dark-mode` guard stamp** ties the cached stylesheet to `/etc/VERSION`,
  `/etc.defaults/VERSION` and the package version; after a DSM or package update the guard
  rebuilds once automatically. Run `darkmode-boot-guard.sh --mark` after a manual rebuild.
- **DSM updates overwrite `/etc` drop-ins?** No — `/etc/systemd/system/*.d` and
  `/usr/local/*` survive DSM updates; the guard stamp simply invalidates and regenerates the
  dark stylesheet once.
- **Do not use the front USB 3.0 port** for the ARC stick/BIOS boot (FL1100 xHCI is not
  bootable on this BIOS); use a rear USB 2.0 port.
