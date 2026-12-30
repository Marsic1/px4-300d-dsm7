# 00 — What you get: feature catalogue with pictures

This page is the "brochure": every feature of this setup, what it does for you, and what it
looks like on the front panel. Technical detail lives in the other docs (`01`–`07`).

> All LCD pictures are **reference renders of the real 128×64 monochrome display**, drawn by
> `lcd/preview_local.py` with sample data (IP `192.168.1.10`, fake CPU/temps) and scaled up
> ×3 for readability. On the NAS they are 1-bit black/white on the ST7565R panel. Regenerate
> them any time with `python3 lcd/preview_local.py` (needs Pillow).

---

## 1. Loader and boot (the "make it fast and self-contained" part)

| Feature | What it gives you |
|---|---|
| **DSM 7.2.2-72806 Update 11 on a PX4-300D** | ARC 1.4.8-microcode loader, model **DS423+** (geminilake platform), kernel 4.4.302+, on the stock Atom D525 / 2 GB / 4-bay hardware |
| **ARC on the internal DOM, no USB stick needed** | Stock ARC3 is 1947 MiB and does not fit the 956 MiB DOM. `build-arc3.sh` rebuilds it at **854 MiB** with only the geminilake kernel modules + redpill LKMs (~386 MiB free), and `dom-write.py` writes MBR + ARC1 + ARC2 + the new ARC3 to the DOM. Boots with nothing plugged in |
| **SATA-hosted loader (ARCBOOT)** | `bzImage-arc` (7 MB) + `initrd-arc` (121 MB) are mirrored in a 127 MiB ext2 partition in the unused gap of disk 1, **outside all RAID arrays**. GRUB prefers it, loads in **~3 s instead of ~112 s**, and falls back to the DOM automatically if the partition is missing or corrupt |
| **Quiet boot** | GRUB timeout 1 s, ARC kernel `loglevel=0`, ARC boot-IP wait 0 — no serial/VGA noise, faster boot |
| **Automatic verification** | `verify-state.sh` prints the whole state (ARCBOOT, ARC3, grub.cfg sha, LCD, services, packages) in one read-only pass; `fat_grub.py selftest` checks the grub.cfg patch logic offline |
| **Rescue path** | The ARC USB stick still boots; GRUB CLI over the `SERIAL_B` serial header can boot ARC3 or DSM manually; PC helpers time the boot from the serial log |

Result: reboot → SSH login ≈ **202–206 s** (DSM shutdown + ARC initrd + DSM kernel); the loader
part of that is ~3 s instead of ~2 minutes.

```
power on
  └─ BIOS → GRUB (ARC1) ──► ARCBOOT on /dev/sata1p4 (fallback: ARC3 on DOM)   ~3 s
       └─ ARC kernel + initramfs ──► kexec DSM kernel (zImage-dsm / initrd-dsm)  ~63 s
            └─ DSM 7.2.2 userspace ──► LCD splash ─► Home screen ─► services    ~70 s
```

---

## 2. Front LCD UI — userspace, no kernel module

A Python daemon (`/usr/local/lcd/lcd_ui.py`) drives the 128×64 ST7565R over ICH9 GPIO and the
backlight through the Fintek F71808E Super-I/O. Nothing to recompile after a DSM update.

### The five info screens

| Screen | Shows |
|---|---|
| **Home** | CPU usage (big), RAM % with bar, uptime, primary IP, CPU temperature |
| **Storage** | Volume 1 usage bar + used/total, `SYS` root usage, `md0` and `md2` RAID state (or `SYNC nn%` during a resync/scrub) |
| **Network** | Link speed (e.g. 1000 Mb/s), RX/TX rate, IP address, Tailscale IP (`TS …`) or MAC, interface name |
| **System** | DSM version, kernel, CPU temp, UPS charge/status (if a UPS is configured), primary MAC |
| **Disks** | BAY 1–4: temperature, SMART health (`OK`/`STBY`/…), or `empty` |

<table>
<tr>
<td align="center"><img src="../lcd/preview/home.png" width="384"><br><sub><b>Home</b></sub></td>
<td align="center"><img src="../lcd/preview/storage.png" width="384"><br><sub><b>Storage</b></sub></td>
</tr>
<tr>
<td align="center"><img src="../lcd/preview/network.png" width="384"><br><sub><b>Network</b></sub></td>
<td align="center"><img src="../lcd/preview/system.png" width="384"><br><sub><b>System</b></sub></td>
</tr>
<tr>
<td align="center"><img src="../lcd/preview/disks.png" width="384"><br><sub><b>Disks</b></sub></td>
<td align="center"><img src="../lcd/preview/clock.png" width="384"><br><sub><b>Night clock</b></sub></td>
</tr>
</table>

### Boot splash, alerts, night clock

| Feature | What it does |
|---|---|
| **Boot splash** | Iomega swirl logo + animated `booting DSM…` dots from the first second of userspace until DSM reaches `multi-user.target`, then switches to Home. The power key is grabbed before the splash, so the button already works during boot |
| **Night clock** | Big `HH:MM` + date instead of the active screen when the backlight mode is `auto`, the level is `low` (22:00–07:00) and no button was touched for 15 s |
| **Alert banner** | Replaces the header on any screen: `RAID md0/md2 DEGRADED`, `CPU HOT nn°C` (≥ 80 °C), `VOLUME nn% FULL` (≥ 90 %) |

<p>
<img src="../lcd/preview/splash_strip.png" width="760"><br>
<sub>Boot splash animation frames: logo → logo + <code>booting DSM</code> → <code>booting DSM...</code></sub>
</p>

<p>
<img src="../lcd/preview/alert.png" width="384"><br>
<sub>Alert banner example (RAID degraded) drawn over the Home screen</sub>
</p>

### Buttons, settings, backlight

| Control | Action |
|---|---|
| Lower button (SELECT) | next screen |
| Upper button (SCROLL) | previous screen |
| Lower button long-press (≥ 1 s) | cycle backlight `high → medium → low → auto → high` |
| Upper button long-press (≥ 1 s) | backlight off / on (on restores the last lit mode, `auto` included) |
| Both buttons together | open/close the settings overlay (inside: SELECT = next row, SCROLL = change value) |

- **Settings overlay** — `DIM` (idle dim after 0–30 min), `OFF` (idle screen-off after 0–2 h),
  `ROTATE` (auto screen rotation 0–60 s), `CLOCK` (night clock on/off). Saved to
  `/usr/local/lcd/settings.json`. Shipped defaults on this NAS: `off_after 600`, `night_clock
  true`, no dim, no rotation.
- **Backlight levels** — `high`, `medium`, `low`, `auto` (high 10:00–17:00, medium 07:00–10:00
  and 17:00–22:00, low 22:00–07:00) and `off`. Every change shows a 2 s popup with three bars.
  State survives reboots (`/usr/local/lcd/display_state`).
- **Idle behaviour** — dim and screen-off are temporary; any button press restores the
  selected mode without changing it.

<table>
<tr>
<td align="center"><img src="../lcd/preview/settings.png" width="384"><br><sub><b>Settings overlay</b></sub></td>
<td align="center"><img src="../lcd/preview/popup_auto_low.png" width="384"><br><sub><b>Backlight popup (auto, night level)</b></sub></td>
</tr>
</table>

### Power button with confirmation (the reason this UI grabs the power key)

Pressing the front **power button** no longer shuts the NAS down instantly (stock DSM/acpid
behaviour). Instead:

1. The LCD lights up (if it was off) and shows **`SHUTDOWN? / TOP = YES / CANCEL IN 10`**,
   counting down from 10 s.
2. Press the **upper (top) button** within 10 s → `SHUTTING DOWN`, `/usr/syno/sbin/synopoweroff`
   runs, the screen keeps showing `SHUTTING DOWN` until the NAS powers off.
3. Press the **power button again**, or wait 10 s → the prompt disappears, nothing happens,
   and the backlight returns to its previous state.

The power key is `EVIOCGRAB`-ed on both ACPI power-button devices (`event0`/`event1`) so
`acpid`/`logind` never see it; if the LCD service dies, the kernel releases the grab and the
stock immediate-shutdown behaviour comes back (fail-safe, not fail-broken). `SIGTERM` from
systemd shows `REBOOTING` / `SHUTTING DOWN` as well, so manual reboots and shutdowns from DSM
also display what is happening.

<table>
<tr>
<td align="center"><img src="../lcd/preview/prompt_shutdown.png" width="384"><br><sub><b>Shutdown prompt</b></sub></td>
<td align="center"><img src="../lcd/preview/power_shutdown.png" width="384"><br><sub><b>Confirmed / DSM shutdown</b></sub></td>
</tr>
<tr>
<td align="center"><img src="../lcd/preview/power_reboot.png" width="384"><br><sub><b>Reboot from DSM</b></sub></td>
<td align="center"><img src="../lcd/preview/splash.png" width="384"><br><sub><b>Boot splash (static logo frame)</b></sub></td>
</tr>
</table>

```mermaid
stateDiagram-v2
    [*] --> Normal
    Normal --> Prompt: power key pressed
    Prompt --> Normal: power key again / timeout
    Prompt --> ShuttingDown: upper button (TOP = YES)
    ShuttingDown --> [*]: synopoweroff
```

---

## 3. DSM boot-time tweaks

| Feature | What it gives you |
|---|---|
| **Dark Mode boot guard** | The `dsm-dark-mode` package rebuilt its stylesheet with 90–100 % of one core for 1–3.5 min on **every** boot. A systemd drop-in replaces start/stop: rebuild only when `/etc/VERSION`, `/etc.defaults/VERSION` or the package version changed, or the theme is missing; stop during reboot leaves the stylesheet intact. Saves minutes per boot and a hot core |
| **Package pruning** | Removed ScsiTarget, HybridShare, ActiveInsight, SupportService, Python2 (fewer services, less RAM). QuickConnect is kept **installed and stopped** because `libsynorelayd.so.7` (needed by Photos/Drive) ships with it |
| **SAS notification fix** | Drop-in so SynologyApplicationService's notification unit points at the real binary even with QuickConnect stopped |
| **Tailscale (optional)** | Static binaries 1.106.6 in `/usr/local/tailscale` + systemd unit (loads `tun`, creates `/dev/net/tun`). The LCD Network screen shows `TS <ip>` once connected |

---

## 4. What's in the box for you (tooling)

| You get | Purpose |
|---|---|
| `scripts/nas/build-arc3.sh` + `dom-write.py` | build the 854 MiB ARC3 and write the DOM (with `--dry-run`, size checks, superblock verification) |
| `scripts/nas/mk-arcboot.sh` + `populate-arcboot.sh` | create the ARCBOOT partition in the disk gap and fill it (no mount; sha256 verified; idempotent) |
| `scripts/nas/fat_grub.py` | read/patch ARC1 (`grub.cfg`, `user-config.yml`) at block level without mounting FAT; quiet + ARCBOOT patches; `selftest` |
| `scripts/nas/install-lcd.sh`, `install-darkmode-guard.sh`, `install-sas-notification-fix.sh` | one-command installers (drop-ins survive DSM updates) |
| `scripts/nas/verify-state.sh` | read-only "is everything as documented?" report |
| `scripts/pc/*` | env-configured SSH helpers (no credentials in files), serial boot-log daemon, GRUB serial console driver, reboot timer |
| `lcd/preview/*.png`, `preview_local.py`, `test_*.py` | 27 reference renders + offline tests for the UI, backlight logic and shutdown prompt (no hardware needed) |
| `docs/01`–`docs/07` | exact state, step-by-step reproduction, boot chain/recovery, LCD, DSM tweaks, troubleshooting, serial console wiring |

---

## 5. What this is not / limits

- **Not a general DSM 7 guide for any x86 box**: it is tuned for the PX4-300D (ARC 1.4.8 is the
  last ARC line that works on this board; DS423+ is the tested model; 4-bay SATA layout).
- **No video output**: the PX4 has no VGA/HDMI; the serial header (`SERIAL_B`) is the only
  console (wiring and terminal setup: [`07-serial-console.md`](07-serial-console.md)), and the
  LCD is the only local display.
- **No hardware transcoding / Photos face recognition** on this Atom: DSM 7 runs, but
  CPU-heavy packages are slow by nature (2 cores, 2 GB).
- **The LCD UI is read-only monitoring + backlight + power**: it does not start/stop packages
  or change DSM settings.
- **Tested hardware**: stock PX4-300D mainboard and front panel, SATA disks partitioned by DSM
  in the standard 4-bay layout (system + swap + data partitions, with a ~127 MiB unused gap
  between swap and data). Disks with a different layout may need ARCBOOT on another disk or
  cannot use the SATA fast path — everything else works without it.
- **Tailscale** needs your own account/auth key; nothing is pre-authenticated in this repo.
