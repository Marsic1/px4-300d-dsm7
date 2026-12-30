# 02 — Reproduce from a stock PX4-300D

Order of work: **DSM 7 on ARC (USB stick) → minify ARC onto the internal DOM → move the
loader kernel/initrd to a SATA disk (ARCBOOT) → LCD UI + power button → DSM tweaks**.
Each part ends with a verification step; `scripts/nas/verify-state.sh` covers everything.

> Warnings before you start
> - A fresh DSM 7 install **wipes the disks** (a new DSM partition layout is created). Back up.
> - Writing the DOM (`dom-write.py`) destroys whatever was on it. The DOM may hold the
>   original Lenovo/Iomega software (its factory bootloader/firmware), a third-party DSM
>   loader or a previous ARC install — after this procedure it holds ARC 1.4.8. If you might
>   ever want the old contents back, dump the DOM first (while booted from the ARC stick):
>   `dd if=/dev/usb1 of=/volume1/dom-backup.img bs=1M`.
> - Partition edits (`mk-arcboot.sh`) only touch the unused gap between p2 and p3; they do
>   not resize md0/md1/md2. Still, do this with a backup and do not interrupt it.
> - `/tmp` on DSM is a ~980 MiB tmpfs wiped on reboot. Scripts copied there must be re-uploaded
>   after a reboot; build images on `/volume1`.

---

## 0. What you need

- PX4-300D with its internal DOM (956 MiB) and at least one SATA disk already in the DSM
  array. `mk-arcboot.sh` needs a free gap of at least 130000 sectors (~127 MiB) between
  partition 2 (swap) and partition 3 (data) of that disk; DSM's standard partition layout on
  the disks of this unit leaves such a gap. Check yours before starting:
  `parted -m -s /dev/sata1 unit s print free` (look for a `free` line between p2 and p3). If
  your disks have no gap, ARCBOOT can be created on another disk that has one (or the fast
  path can be skipped — the setup works without it, just with the slower DOM load).
- USB stick ≥ 4 GB for the ARC image (later only needed for recovery).
- `arc-1.4.8-microcode.img.zip` (unzips to `arc.img`, 2 GB) — sha256 of the zip
  `0637359ada4033de771ead58786559c0a224021d75f5cb7e177f39e6af48f0c9`.
- `DSM_DS423+_72806.pat` — sha256 `ceb0fb57773ecd49793df8474338f57cf2dd93113dfc272972636d27893cfd0f`.
- A PC with Python 3 and `paramiko` (+ `pyserial` for the serial helpers):
  `pip install paramiko pyserial`.
- Strongly recommended: a 3.3 V USB-TTL adapter or an Arduino on the mainboard `SERIAL_B`
  header (115200 8N1). The PX4 has **no video output**; the serial port is the only way to
  see GRUB, the ARC menu and kernel messages, and the only rescue path if the loader breaks.
  Wiring, pinout and terminal setup are explained step by step in
  [`07-serial-console.md`](07-serial-console.md).

Copy this repository to the NAS once (it will live in `/volume1/px4/px4-300d-dsm7`):

```sh
# on the PC, from the folder that contains px4-300d-dsm7/
tar czf px4-repo.tgz px4-300d-dsm7
export PX4_HOST=192.168.1.50 PX4_USER=admin PX4_PASS=secret   # adjust
python px4-300d-dsm7/scripts/pc/ssh_put.py px4-repo.tgz /tmp/px4-repo.tgz
python px4-300d-dsm7/scripts/pc/ssh_run.py --sudo \
  "mkdir -p /volume1/px4 && tar xzf /tmp/px4-repo.tgz -C /volume1/px4"
REPO=/volume1/px4/px4-300d-dsm7     # on the NAS
```

---

## 1. Install DSM 7.2.2-72806 with ARC 1.4.8-microcode on the USB stick

1. Flash `arc.img` to the USB stick in DD/image mode (Rufus "DD image", balenaEtcher, or
   `dd if=arc.img of=/dev/sdX bs=4M`). Label the stick `ARC`.
2. Put the stick in a **rear USB 2.0 port** (the front blue USB 3.0 port is an FL1100 xHCI
   controller that the BIOS cannot boot from).
3. Enter the BIOS (mash `Del` on a **USB keyboard** right after power-on; the serial port
   shows POST progress but do not count on the BIOS taking keyboard input over serial) and set
   the **USB stick above the internal DOM** in the boot order. Save & exit.
4. ARC 1.4.8 boots into **Config Mode**. Open `http://<nas-ip>:7080` (login `root` / `arc`) or
   use the serial menu. Configure:
   - Model **DS423+** (geminilake), DSM **7.2.2 (72806)**, loader branch **microcode**.
   - Serial and MACs: your own (or generate); the config used here is
     `config/arc/user-config.yml.example` — change `sn`, `eth0`, `eth1` and copy it to
     `/user-config.yml` on the stick's ARC1 if you prefer a ready-made config.
   - `SataPortMap=4` / 4 SATA drives, 2 NICs, satadom on 2, `bootipwait 0`, `loglevel 0`,
     `directboot false`, `kernelload power` (all already in the example file).
   - **Build loader**, then **Boot loader**.
5. On the PC, open Synology Assistant or `find.synology.com`; the NAS appears as **DS423+**,
   "Not installed". Manual install → `DSM_DS423+_72806.pat`. Accept the disk wipe.
6. Create the admin account, set the static IP, enable **SSH** (Control Panel → Terminal & SNMP).
7. Control Panel → Update & Restore → update to **7.2.2-72806 Update 11** (same build number).

Verify: `ssh` works, `cat /etc/VERSION` shows `productversion="7.2.2"`, `buildnumber="72806"`,
`smallfixnumber="11"`; `/proc/cmdline` contains `syno_hw_version=DS423+` and ends with
`kexecboot`.

Device naming while booted from the stick: the **stick** is `/dev/synoboot` (`synoboot1/2/3`),
the **internal DOM** is `/dev/usb1` (and `/dev/usb1p1..p3`). Confirm before any write:

```sh
blockdev --getsize64 /dev/synoboot /dev/usb1   # DOM is 1002438656 bytes (978944 KiB)
```

---

## 2. Connect from the PC (optional but used everywhere below)

```sh
export PX4_HOST=192.168.1.50 PX4_USER=admin PX4_PASS=secret
P=px4-300d-dsm7/scripts/pc
python $P/ssh_run.py "uptime"
python $P/ssh_run.py --sudo "sh $REPO/scripts/nas/verify-state.sh"
python $P/ssh_put.py scripts/nas/fat_grub.py /tmp/fat_grub.py
python $P/ssh_get.py --sudo --cmd "python3 /tmp/fat_grub.py cat /grub.cfg" grub.cfg
```

All scripts in `scripts/nas/` are run **as root on the NAS** (`ssh_run.py --sudo "sh …"` or
an interactive root shell).

---

## 3. Minify ARC and write it to the internal DOM (no USB stick needed to boot)

The stock ARC3 is 1947 MiB and does not fit in the 956 MiB DOM. `build-arc3.sh` rebuilds it
at 854 MiB with only the geminilake kernel modules and the geminilake redpill LKMs, keeping
the label `ARC3` and the UUID of the source partition.

**Do this while booted from the ARC stick** (stick = `/dev/synoboot`, DOM = `/dev/usb1`).

```sh
# on the NAS as root (REPO=/volume1/px4/px4-300d-dsm7)
cp $REPO/scripts/nas/build-arc3.sh $REPO/scripts/nas/dom-write.py /tmp/
sh /tmp/build-arc3.sh /dev/synoboot3 /volume1/arc3.img 854
# -> extracts ~440 MiB to /tmp, trims modules/ and lkms/, writes an 854 MiB ext4 image
# -> prints: volume name ARC3, same UUID, Block count 218624, Free blocks ~102800

python3 /tmp/dom-write.py /volume1/arc3.img --dry-run   # shows sectors, writes nothing
python3 /tmp/dom-write.py /volume1/arc3.img             # writes /dev/usb1 from /dev/synoboot
rm -f /volume1/arc3.img
```

`build-arc3.sh` details: needs ~450 MiB in `/tmp` and ~1.4 GiB free on the output filesystem;
removes `.bash_history`, generated SSH host keys and `lost+found`; keeps `addons/`, `configs/`,
`custom/`, `patches/`, `users/`, `ssh/sshd_config` etc.; verifies nothing itself, so run:

```sh
debugfs -R "stats" /dev/usb1p3 2>/dev/null | grep -E 'volume name|UUID|Block count|Free blocks'
debugfs -R "ls -p /modules" /dev/usb1p3 2>/dev/null
debugfs -R "ls -p /lkms" /dev/usb1p3 2>/dev/null
```

`dom-write.py` copies MBR + ARC1 + ARC2 verbatim from the stick, patches MBR partition 3 size
to 1748992 sectors, writes the ARC3 image, fsyncs and prints the resulting partition table and
ARC3 superblock (label `ARC3`). It refuses an image that does not fit in the destination.

**Switch to the DOM:** remove the ARC stick (or set the internal DOM first in the BIOS boot
order) and power on. The NAS must boot to DSM 7 with `/proc/cmdline` ending in `kexecboot`.
Now `synoboot*` are the DOM's partitions again.

Verify: `sh $REPO/scripts/nas/verify-state.sh` → ARC3 = 218624 blocks, ~98800 free,
geminilake-only modules/lkms; `blockdev --getsize64 /dev/synoboot` = 1002438656.

Keep the stick with ARC 1.4.8 as a rescue loader: booting from it still works (it contains the
unmodified 1947 MiB ARC3).

---

## 4. Mirror the ARC kernel/initrd to the SATA disk and make GRUB prefer it

GRUB loads the 7 MB kernel and 121 MB initrd from USB (BIOS USB path, 12 MB/s-ish on this
board) in ~112 s; from a SATA partition it takes ~3 s. The files are put in an ext2 partition
in the unused 127 MiB gap between p2 (swap) and p3 (data) of `/dev/sata1` — outside every RAID.

Run on the NAS as root (booted from the DOM; `synoboot3` is the DOM's ARC3):

```sh
cp $REPO/scripts/nas/mk-arcboot.sh $REPO/scripts/nas/populate-arcboot.sh $REPO/scripts/nas/fat_grub.py /tmp/
sh /tmp/mk-arcboot.sh /dev/sata1          # creates GPT p4 "ARCBOOT", 9176832s..9437183s
sh /tmp/populate-arcboot.sh /dev/sata1p4 /dev/synoboot3
#   -> ext2 4K, label ARCBOOT, 256 inodes, copies bzImage-arc + initrd-arc from ARC3,
#      checks sha256 against the source, e2fsck -fn
python3 /tmp/fat_grub.py apply-all        # quiet patch + ARCBOOT block on ARC1 (/dev/synoboot1)
python3 /tmp/fat_grub.py info             # expect size=5395, sha256 e3970ccc…, ARCBOOT-patched=True
```

`mk-arcboot.sh` is idempotent (does nothing if `:ARCBOOT:` exists), finds the free gap with
`parted -m` and creates the device node from sysfs if udev does not. `populate-arcboot.sh`
needs no mount: it extracts the files with `debugfs` and writes the filesystem with
`mke2fs -d`; a second run only verifies hashes (`FORCE=1` reformats).
`fat_grub.py apply-all` is idempotent as well; `fat_grub.py selftest` runs the patch logic on
the three reference files in `config/` without touching a device.

Reboot. Expected on the serial console:

```
GNU GRUB  version 2.12
... menu ...
Loading Arc Kernel ...        (≈ 0.2–0.4 s)
Loading Arc Initramfs ...     (≈ 2.4–2.6 s)
Booting...
```

Verify after boot: `verify-state.sh` shows the ARCBOOT partition with both files and the
patched grub.cfg; `/proc/cmdline` ends with `kexecboot`. If ARCBOOT is missing/corrupt at
boot, GRUB falls back to ARC3 on the DOM automatically (nothing else to do).

More detail and the recovery procedure (GRUB CLI over serial) are in `docs/03-boot-chain.md`.

---

## 5. Front LCD UI and power button

Hardware and behaviour are described in `docs/04-lcd-ui.md`, with reference screenshots of
every screen in `docs/00-features.md`; installation is one script:

```sh
sh $REPO/scripts/nas/install-lcd.sh
```

It installs `/usr/local/lcd/{lcd_ui.py,port_backend.py,px4_backlight.py}`, unpacks the
bundled Pillow 10.4.0 wheel into `/usr/local/lcd/pylibs` (DSM's `/usr/bin/python3` is 3.8 and
has no pip), installs `px4-lcd.service`, enables it in `sysinit.target` (so the boot splash
appears early) and restarts it. It keeps the previous UI as `lcd_ui.py.prev`.

Verify:

```sh
systemctl is-active px4-lcd
journalctl -u px4-lcd --no-pager | grep -m1 'power key grabbed'
cat /usr/local/lcd/settings.json
```

Expected journal line: `power key grabbed: /dev/input/event0, /dev/input/event1`. The LCD shows
the Iomega logo + "booting DSM…" dots during boot, then the Home screen.

Quick hardware test of the power button: press the front power button → LCD shows
`SHUTDOWN? / TOP = YES / CANCEL IN 10`; press the **upper** button (SCROLL) within 10 s →
`SHUTTING DOWN` and the NAS powers off. Pressing the power button again (or waiting) cancels
and returns to the previous screen. On the next power-on, the LCD shows the splash again.

---

## 6. DSM tweaks (optional but part of this state)

### 6.1 "Dark Mode for DSM" boot guard

The SynoCommunity package `dsm-dark-mode` runs `darkgen.py` on every start: 90–100 % of one
Atom core for 1–3.5 min on every boot, and its stop action rewrites the stylesheet to "off" so
the rebuild happens again on the next boot. The guard replaces the unit's ExecStart/ExecStop:

```sh
sh $REPO/scripts/nas/install-darkmode-guard.sh
```

- start: rebuilds only if `/etc/VERSION`, `/etc.defaults/VERSION` or the package version
  changed, or the theme/status is missing → otherwise exits immediately;
- stop: during reboot/poweroff leaves the stylesheet alone; a real stop still turns the theme
  off through the package's own `synopkgctl stop`.

After a manual regeneration run `/usr/local/bin/darkmode-boot-guard.sh --mark` to refresh the
stamp (`/var/packages/dsm-dark-mode/var/guard.stamp`).

### 6.2 Remove unneeded packages, keep QuickConnect installed but stopped

Uninstall in Package Center (or `synopkg uninstall <name>`): **ScsiTarget, HybridShare,
ActiveInsight, SupportService, Python2**. Free RAM and fewer boot services.

**QuickConnect**: uninstall it only to reinstall it immediately and stop it — Synology
Application Service (Photos/Drive) links against `libsynorelayd.so.7` which ships with
QuickConnect:

```sh
synopkg install QuickConnect
synopkg stop QuickConnect
```

### 6.3 Synology Application Service notification fix

Starting SAS through `synopkgctl` removes the `/usr/local/bin/notification_send` symlink and
its unit then fails without QuickConnect running. The drop-in points the unit directly at the
real binary:

```sh
sh $REPO/scripts/nas/install-sas-notification-fix.sh
```

### 6.4 Tailscale (optional remote access)

Tested with Tailscale **1.106.6** static binaries:

```sh
mkdir -p /usr/local/tailscale
# download tailscale_1.106.6_amd64.tgz from https://pkgs.tailscale.com/stable/#static on the PC,
# upload it with ssh_put.py, then on the NAS:
tar xzf /volume1/tailscale_1.106.6_amd64.tgz -C /tmp
cp /tmp/tailscale_1.106.6_amd64/tailscale /tmp/tailscale_1.106.6_amd64/tailscaled /usr/local/tailscale/
chmod 755 /usr/local/tailscale/tailscale /usr/local/tailscale/tailscaled
cp $REPO/systemd/tailscaled.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now tailscaled
/usr/local/tailscale/tailscale --socket=/run/tailscale/tailscaled.sock up --authkey=tskey-...
```

The unit loads `tun`, creates `/dev/net/tun` if missing (DSM has no udev rule for it) and keeps
state in `/usr/local/tailscale/`. Check with `systemctl is-active tailscaled` and
`/usr/local/tailscale/tailscale --socket=/run/tailscale/tailscaled.sock status`.

---

## 7. Final verification

```sh
sh $REPO/scripts/nas/verify-state.sh
```

Walk through `docs/01-state.md` §7 and confirm every line. Then reboot once and run it again:
everything must come back by itself (LCD splash + Home, power key grabbed, dark mode status
`ok` without a rebuild, ARCBOOT used for loading, all units active).

For boot timing, with the serial logger running on the PC:

```sh
python scripts/pc/serial_daemon.py        # terminal 1: owns COM7, writes serial.log
python scripts/pc/reboot_watch.py         # terminal 2: reboots and prints marker times
```
