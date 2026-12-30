# PX4-300D → DSM 7.2.2 (DS423+): loader, LCD UI, power button, boot speed-ups

Reproducible configuration, scripts and documentation for running **Synology DSM 7.2.2-72806
Update 11** on a **Lenovo / Iomega PX4-300D** NAS (Intel Atom D525, 2 GB RAM, 4 bays, no
video out) with the **ARC 1.4.8-microcode** loader, plus the customisations built on top of it.

Everything here was developed and verified on a real unit. The repository is written so that
another PX4-300D owner — or an AI assistant acting for them — can read it top to bottom and
bring a stock PX4-300D to exactly this state, or pick a single piece (LCD UI, power button,
SATA-hosted loader) and apply only that.

**Full feature catalogue with every screenshot: [`docs/00-features.md`](docs/00-features.md).**

---

## Features at a glance

**Loader & boot**
- DSM **7.2.2-72806 Update 11** on the PX4-300D via **ARC 1.4.8-microcode** (model DS423+).
- ARC **minified onto the internal 956 MiB DOM** (ARC3 854 MiB, geminilake-only modules/LKMs,
  ~386 MiB free) — boots with no USB stick plugged in.
- ARC kernel + initrd **mirrored on a SATA disk** (`ARCBOOT`, 127 MiB ext2 in the free gap of
  disk 1, outside the RAID) and preferred by GRUB with automatic DOM fallback: kernel/initrd
  load in **~3 s instead of ~112 s**.
- Quiet boot (GRUB timeout 1 s, `loglevel=0`, no boot-IP wait), automatic state verification,
  serial/GRUB recovery tooling.

**Front LCD UI** (pure userspace, no kernel module, survives DSM updates)
- **5 info screens**: Home (CPU/RAM/uptime/IP/temp), Storage (volume/SYS/md0/md2 + sync %),
  Network (link speed/RX/TX/IP/Tailscale IP/MAC), System (DSM/kernel/temp/UPS/MAC),
  Disks (BAY 1–4 temp + SMART health).
- **Boot splash** (Iomega swirl + animated `booting DSM…`), **night clock**, **alert banner**
  (RAID degraded / CPU ≥ 80 °C / volume ≥ 90 % full).
- **Settings overlay** (idle dim, idle screen-off, auto screen rotation, night clock).
- **Backlight**: high / medium / low / auto (time of day) / off, long-press shortcuts, 2 s
  popup, state persisted across reboots.

**Power button**
- Pressing the front power button shows **`SHUTDOWN? / TOP = YES / CANCEL IN 10`** on the LCD;
  the **upper button confirms**, pressing power again or waiting 10 s cancels; confirmed
  shutdown runs `synopoweroff` and shows `SHUTTING DOWN`. `REBOOTING`/`SHUTTING DOWN` also
  appear on DSM-initiated reboots. The ACPI key is grabbed from the first second of userspace;
  if the service dies, stock behaviour returns.

**DSM tweaks**
- **Dark-mode boot guard**: no 1–3.5 min `darkgen` rebuild on every boot (rebuilds only after
  DSM/package changes).
- Unused packages removed; QuickConnect kept installed+stopped (required by Photos/Drive).
- SAS notification drop-in; optional **Tailscale 1.106.6** static binaries + systemd unit.

**Tooling & docs**
- NAS scripts: `build-arc3.sh`, `dom-write.py`, `mk-arcboot.sh`, `populate-arcboot.sh`,
  `fat_grub.py` (block-level FAT edits, no mount), three installers, `verify-state.sh`.
- PC helpers: env-configured SSH helpers, Arduino serial boot-log daemon, GRUB serial console
  driver, reboot timer.
- 27 reference renders of every LCD screen, offline UI tests, and docs `00`–`06`.

### What it looks like

<table>
<tr>
<td align="center"><img src="lcd/preview/home.png" width="384"><br><sub><b>Home</b></sub></td>
<td align="center"><img src="lcd/preview/storage.png" width="384"><br><sub><b>Storage</b></sub></td>
</tr>
<tr>
<td align="center"><img src="lcd/preview/network.png" width="384"><br><sub><b>Network</b></sub></td>
<td align="center"><img src="lcd/preview/system.png" width="384"><br><sub><b>System</b></sub></td>
</tr>
<tr>
<td align="center"><img src="lcd/preview/disks.png" width="384"><br><sub><b>Disks</b></sub></td>
<td align="center"><img src="lcd/preview/clock.png" width="384"><br><sub><b>Night clock</b></sub></td>
</tr>
<tr>
<td align="center"><img src="lcd/preview/settings.png" width="384"><br><sub><b>Settings overlay</b></sub></td>
<td align="center"><img src="lcd/preview/alert.png" width="384"><br><sub><b>Alert banner</b></sub></td>
</tr>
<tr>
<td align="center"><img src="lcd/preview/prompt_shutdown.png" width="384"><br><sub><b>Power button prompt</b></sub></td>
<td align="center"><img src="lcd/preview/power_shutdown.png" width="384"><br><sub><b>Shutdown screen</b></sub></td>
</tr>
</table>

<p>
<img src="lcd/preview/splash_strip.png" width="760"><br>
<sub>Boot splash animation frames (logo → logo + <code>booting DSM</code> → <code>booting DSM...</code>)</sub>
</p>

*Reference renders of the real 128×64 1-bit display, drawn with sample data by
`lcd/preview_local.py` and upscaled ×3. More images (popups, reboot screen, logo) in
[`docs/00-features.md`](docs/00-features.md).*

---

## What the final state looks like

| Area | Result |
|---|---|
| Loader / DSM | ARC 1.4.8-microcode, model **DS423+** (geminilake), DSM **7.2.2-72806 U11**, kernel 4.4.302+ (ARC kernel 6.6.68) |
| Internal DOM (956 MiB) | ARC written directly to the DOM: ARC1 (FAT32, 50 MiB) + ARC2 (ext4, 50 MiB) + **ARC3 rebuilt at 854 MiB** with only the geminilake kernel modules and redpill LKMs (~390 MiB free) |
| Loader speed | ARC kernel + initrd are **mirrored on a SATA disk** (`ARCBOOT` partition in the free gap of disk 1, outside the RAID) and preferred by GRUB with automatic fallback to the DOM → GRUB loads the kernel/initrd in **~3 s instead of ~112 s** |
| Quiet boot | ARC kernel loglevel 0, ARC boot IP wait 0, stock GRUB timeout 1 s |
| Front LCD | Pure userspace Python UI (`/usr/local/lcd`), **no kernel module**: 5 info screens, boot splash, alerts, night clock, settings menu, backlight modes + auto, dim/off, rotation |
| Power button | LCD service grabs the ACPI power key: pressing it shows **SHUTDOWN?** on the LCD; the **top button confirms**, pressing power again or waiting 10 s cancels; shutdown runs `synopoweroff` and shows SHUTTING DOWN / REBOOTING |
| DSM boot time | "Dark Mode for DSM" rebuild guard + removed unused packages + SAS notification fix + Tailscale → desktop in ~3–4 min instead of ~6+ min |
| Remote access | Tailscale 1.106.6 static binaries in `/usr/local/tailscale` with a systemd unit (optional) |

---

## Repository map

```
README.md                     this file
LICENSE                       MIT
config/
  grub.cfg.arc148-stock       ARC 1.4.8 grub.cfg as shipped (for diff / rollback)
  grub.cfg.arc148-quiet       stock + quiet patch (timeout 1, loglevel 0)
  grub.cfg.arc148-sata-arcboot  quiet + ARCBOOT preference block (final, used on the NAS)
  arc/user-config.yml.example ARC 1.4.8 user-config for DS423+ on PX4 (SN/MAC placeholders)
lcd/
  lcd_ui.py                   the LCD UI daemon (screens, buttons, backlight, power key, splash)
  port_backend.py             ST7565R over ICH9 GPIO via /dev/port (no kernel module)
  px4_backlight.py            Fintek F71808E GPIO30-32 backlight (off/low/medium/high)
  px4-lcd.service             systemd unit (starts before sysinit.target)
  dist/pillow-...cp38...whl   Pillow 10.4.0 wheel for DSM's Python 3.8 (unpacked to pylibs/)
  preview/*.png               reference renders of every screen (what the LCD should show)
  preview_local.py, test_bl.py, test_shutdown_prompt*.py, gpio_diag.py, fintek_probe.py
scripts/nas/                  scripts that run on the NAS as root (DSM)
  build-arc3.sh               build the 854 MiB geminilake-only ARC3 image
  dom-write.py                write MBR+ARC1+ARC2 from the ARC stick + the new ARC3 to the DOM
  mk-arcboot.sh               create the ARCBOOT GPT partition in the gap of /dev/sata1
  populate-arcboot.sh         format ARCBOOT (ext2, label ARCBOOT) and copy bzImage-arc/initrd-arc
  fat_grub.py                 read/patch grub.cfg + user-config on ARC1 at block level (no mount)
  install-lcd.sh              install the LCD UI + service
  install-darkmode-guard.sh   install the dark-mode boot guard drop-in
  install-sas-notification-fix.sh  fix SynologyApplicationService when QuickConnect is stopped
  verify-state.sh             read-only state report (run after every reboot/update)
scripts/pc/                   helpers that run on your PC (Windows/macOS/Linux, Python + paramiko)
  px4common.py                env-var config + SSH/sudo helpers
  ssh_run.py / ssh_put.py / ssh_get.py
  serial_daemon.py            Arduino serial logger for the NAS UART (SERIAL_B header)
  grub_ctl.py                 drive the GRUB serial console through serial_daemon.py
  reboot_watch.py             reboot over SSH and time the boot from the serial log
systemd/
  px4-lcd.service             (same file as lcd/px4-lcd.service)
  darkmode-boot-guard.sh      guard script installed to /usr/local/bin
  darkmode-override.conf      drop-in for pkgctl-dsm-dark-mode.service
  sas-notification_send-override.conf  drop-in for SynologyApplicationService
  tailscaled.service          Tailscale unit (uses /usr/local/tailscale binaries)
docs/
  00-features.md              feature catalogue with every LCD screenshot (start here)
  01-state.md                 exact end state, partitions, files, timings, checklist
  02-reproduce.md             step-by-step from a stock PX4-300D to this state
  03-boot-chain.md            ARCBOOT + grub.cfg patch explained, serial recovery
  04-lcd-ui.md                LCD hardware, screens, buttons, backlight, power button
  05-dsm-tweaks.md            dark-mode guard, package pruning, SAS fix, Tailscale
  06-troubleshooting.md       symptoms → cause → fix
  07-serial-console.md        how to wire and use the SERIAL_B serial console (pinout, adapters, terminal)
```

---

## How to use this repo

**If you want to see what you are getting** (features and screenshots, no commands):
[`docs/00-features.md`](docs/00-features.md).

**If you want the whole setup** (fresh DSM 7 install on a stock PX4-300D):

1. Read `docs/01-state.md` (what you get) and `docs/02-reproduce.md` (the procedure).
2. Follow `docs/02-reproduce.md` in order. Every step has a "verify" command.
3. After each reboot or DSM/ARC update run `sh scripts/nas/verify-state.sh` on the NAS.

**If you only want one piece:**

| Want | Read | Install |
|---|---|---|
| Front LCD UI (screens, splash, backlight) | `docs/04-lcd-ui.md` | `sh scripts/nas/install-lcd.sh` |
| Power button shutdown prompt | `docs/04-lcd-ui.md` | comes with the LCD UI |
| Faster ARC load (SATA-hosted kernel) | `docs/03-boot-chain.md` | `mk-arcboot.sh`, `populate-arcboot.sh`, `fat_grub.py apply-all` |
| Loader on the internal DOM (no USB stick) | `docs/02-reproduce.md` step 3 | `build-arc3.sh`, `dom-write.py` |
| Faster DSM boot (dark mode / packages) | `docs/05-dsm-tweaks.md` | `install-darkmode-guard.sh`, `install-sas-notification-fix.sh` |
| Serial console (wiring + terminal) / boot rescue | `docs/07-serial-console.md`, `docs/03-boot-chain.md` | none — adapter on the `SERIAL_B` header + `scripts/pc/serial_daemon.py` |

**If you are an AI assistant:** read `docs/01-state.md` first (facts + invariants), then the doc
for the part you are asked to change. The "Do not" list in `docs/01-state.md` matters: a few
things on this machine look wrong but are required (uncompressed `initrd-dsm`, QuickConnect
installed but stopped, GRUB needing `insmod part_gpt`, …).

---

## PC side quick start

```sh
pip install paramiko pyserial          # pyserial only for the serial helpers
export PX4_HOST=192.168.1.50 PX4_USER=admin PX4_PASS=secret

python scripts/pc/ssh_run.py "uname -a"
python scripts/pc/ssh_run.py --sudo "sh /tmp/verify-state.sh"
python scripts/pc/ssh_put.py scripts/nas/verify-state.sh /tmp/verify-state.sh
python scripts/pc/ssh_get.py --sudo --cmd "python3 /tmp/fat_grub.py info" info.txt
```

The NAS scripts under `scripts/nas/` are meant to be copied to the NAS (e.g. `/volume1/px4/`
or `/tmp`, remembering `/tmp` is wiped on reboot) and run as root there.

---

## Hardware facts

- Lenovo / Iomega PX4-300D (Iomega StorCenter px4-300d), AMI BIOS 2011, **no video output**,
  serial header `SERIAL_B` (115200 8N1, 3.3 V TTL — see [`docs/07-serial-console.md`](docs/07-serial-console.md)
  for pinout, wiring and terminal setup).
- Intel Atom D525 (2 cores / 4 threads, 1.8 GHz), 2 GB DDR3 (stock; DSM 7 runs fine, more RAM helps).
- 4 SATA bays, 2 × Gigabit Ethernet, 3.5" disk trays.
- Internal USB DOM: SMI controller, **956 MiB** visible (978944 KiB), VID 0x090c / PID 0x1000,
  exposed as `/dev/synoboot` when it is the boot device (partitions `synoboot1/2/3`).
- Front panel: **ST7565R 128×64** LCD bit-banged over ICH9 GPIO (no kernel driver needed),
  2 buttons (lower = SELECT, upper = SCROLL), backlight via Fintek F71808E GPIO30–32.
- A Fresco Logic FL1100 USB 3.0 controller is present but not bootable on this BIOS.

---

## Credits

- [ARC loader](https://github.com/AuxXxilium/arc) 1.4.8-microcode by AuxXxilium (loader, DSM
  patching, redpill LKMs). PX4-300D-specific work: ARC 1.4.8 is the last line that builds
  cleanly for this board; >= 1.5.x hangs on model selection.
- Synology DSM 7.2.2-72806 for DS423+ (`DSM_DS423+_72806.pat`) and the GPL sources that made
  the ICH9 GPIO / F71808E register work possible.
- The lenovoEMC px4-300d community (LCD pinout, F71808E backlight pins, `ums8485md` kernel
  driver) — this repo replaces the kernel driver with a pure-userspace backend.
- Pillow (bundled wheel), Tailscale (static binaries).

## License

MIT — see `LICENSE`. No warranty: patching a bootloader and partition tables can brick the
install or lose data; keep backups and read the warnings in the docs.
