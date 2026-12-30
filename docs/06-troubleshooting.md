# 06 — Troubleshooting

Symptom → cause → fix. Run `sh scripts/nas/verify-state.sh` (as root on the NAS) first; it
shows most of the state at once.

## Boot / loader

**GRUB shows `error: no such device: ARCBOOT.` and boots slowly from the DOM**
- Cause: `insmod part_gpt` missing before `search --label ARCBOOT` (GRUB does not autoload
  partition maps, so `(hd1,gpt4)` does not exist either).
- Fix: re-apply the block with `python3 fat_grub.py apply-all` on the right ARC1 device
  (booted from the DOM: `/dev/synoboot1`; booted from the stick while patching the DOM:
  `PX4_ARC1_DEV=/dev/usb1p1`). Check `fat_grub.py info` → `ARCBOOT-patched=True`.

**Boot works but takes ~112 s longer than it should (ARCBOOT exists)**
- Check `fat_grub.py info` on the device you actually boot from. Common mistake: patched the
  stick's ARC1 while booting the DOM (or vice versa). Use `PX4_ARC1_DEV=/dev/usb1p1` when
  booted from the stick.
- Check ARCBOOT contents: `debugfs -R "ls -l /" /dev/sata1p4` must list `bzImage-arc` and
  `initrd-arc` with sizes 7033856 / 121215414. If empty or the partition is gone:
  `sh populate-arcboot.sh /dev/sata1p4 /dev/synoboot3` (or `mk-arcboot.sh` first if p4 is
  missing).
- On the serial console, at the GRUB menu press `c`: `insmod part_gpt`, `search --label ARCBOOT`
  must print `hd1,gpt4`.

**Update / Recovery / Reinstall entries missing from the GRUB menu**
- Cause: the ARCBOOT block was inserted before the parse-time checks
  (`if [ -s /zImage-dsm -a -s /initrd-dsm ]` / `if [ -e /automated ]`), so they ran with
  `$root` on ARCBOOT.
- Fix: restore stock and re-apply: `python3 fat_grub.py set config/grub.cfg.arc148-stock`
  then `python3 fat_grub.py apply-all`. (The repo's `config/grub.cfg.arc148-sata-arcboot` is
  the known-good 5395-byte file, sha256 `e3970ccc…`.)

**ARC Config Mode fails / hangs at model selection or "Build loader"**
- Cause: ARC >= 1.5.x is broken on the PX4-300D.
- Fix: reflash the ARC USB stick with 1.4.8-microcode (`arc.img`) and keep model **DS423+**.

**DSM installer does not find the NAS after ARC boots**
- Check the serial log; verify `SataPortMap`/4 drives, 2 NICs, and that the other NIC port
  is not the one that got the DHCP lease. ARC's config (`user-config.yml`) has `nic: 2`,
  `satadrives: 4`.

**Panic `RAMDISK: EOF while reading compressed data`**
- Cause: `initrd-dsm` on ARC3 was gzipped. ARC expects it uncompressed (`rd-compressed:
  "false"`).
- Fix: rebuild ARC3 with `build-arc3.sh` from the stock stick (it copies files as they are),
  or extract the original `initrd-dsm` (183,476,736 B) uncompressed back to ARC3.

**`/dev/synoboot` and `/dev/usb1` confusion when writing the DOM**
- Booted from the ARC stick: stick = `/dev/synoboot` (`synoboot1..3`), DOM = `/dev/usb1`.
- Booted from the DOM/SATA: DOM = `/dev/synoboot` (`synoboot1..3`), the stick (if inserted)
  is `/dev/usb1`.
- Always confirm sizes before writing: DOM = `1002438656` bytes (`978944` KiB), the stick is
  ≥ 2 GB. `dom-write.py --dry-run` prints the sizes/sectors it would write.

## ARC3 / DOM

**`build-arc3.sh`: `extraction failed` or `rdump` errors**
- Needs ~450 MiB free in `/tmp` (it prints the tail of debugfs errors now) and ~1.4 GiB free
  on the output filesystem; put the output on `/volume1`, not `/tmp`.
- Source must be the partition labelled `ARC3` (the script refuses anything else). When
  booted from the stick that is `/dev/synoboot3`; the DOM's ARC3 is `/dev/usb1p3`.

**`dom-write.py`: `image does not fit`**
- Wrong `--dst` (e.g. pointing at a stick instead of the DOM) or an image built with a size
  > 854 MiB. Rebuild with `build-arc3.sh <src> <out> 854`.

**ARC3 free space / inodes**
- 854 MiB = 218624 blocks, 54656 inodes; ~98800 blocks (~386 MiB) free after minification.
  Do not grow files in ARC3 (logs, `.bash_history` is stripped by the builder).

## LCD UI

**`systemctl status px4-lcd` shows a restart loop**
- `journalctl -u px4-lcd --no-pager -n 30`:
  - `ModuleNotFoundError: PIL` → Pillow not unpacked; re-run `install-lcd.sh` (it unpacks
    `lcd/dist/pillow-…whl` into `/usr/local/lcd/pylibs` and checks `import PIL`).
  - `PermissionError: /dev/port` → service must run as root (unit has no `User=`).
  - `OSError` opening `/sys/bus/pci/devices/0000:00:1f.0/config` → unexpected PCI layout;
    run `gpio_diag.py` and compare GPIOBASE (0x480).

**Screen stays black / shows garbage**
- Check `python3 gpio_diag.py` (GPIO levels, pins) and the backlight (`fintek_probe.py`).
- Backlight off is not a display failure: long-press the upper button to toggle it on, or
  check `/usr/local/lcd/display_state` (`off auto` = off with last lit mode auto). Delete the
  file and restart the service to reset to `high high`.
- `gpio_diag.py` shows `buttons: select(bit4)=1 scroll(bit5)=1` when nothing is pressed.

**Buttons do nothing**
- Check levels with `gpio_diag.py` while pressing: bits 4/5 must go to 0. If not, the
  buttons are not wired to ICH9 GPIO4/5 on this board revision.
- Long-press requires ≥ 1.0 s; both-button chord opens settings and swallows the presses.

**Backlight does not change / popup missing**
- `px4_backlight.py` drives F71808E GPIO30–32 through `/dev/port` 0x2e; if another tool
  (e.g. `gpio-f7188x`) is loaded and owns the pins, remove it. `fintek_probe.py` dumps the
  block read-only.

**Power button still shuts down instantly**
- The grab is done by `lcd_ui.py`. Check the journal for `power key grabbed:
  /dev/input/event0, /dev/input/event1`. If the service is not running (or crashed) the
  kernel releases the grab and stock DSM (`acpid`/`logind`) shuts down on the key.
- Only one process can grab an evdev device; if another tool grabs the power key, the grab
  fails.
- The grab happens before the boot splash; if you press the button in the first seconds of
  kernel boot (before userspace) stock behaviour applies.

**Power button prompt shows, but the top button does not confirm**
- The confirm button is SCROLL = **upper** button = GPIO5. The lower button (SELECT) is
  ignored while the prompt is up. The prompt cancels itself after 10 s (`SHUTDOWN_PROMPT_SECONDS`).
- If the prompt was opened while the backlight was off, the screen lights up at the last
  effective level for the duration of the prompt.

**LCD stuck on the boot splash**
- The splash runs until `systemctl is-active multi-user.target` succeeds. Check
  `systemctl --failed` and `journalctl -b -p err`; the UI is fine, DSM boot is stuck.

## DSM tweaks

**`darkgen` still runs on every boot**
- `systemctl show -p ExecStart pkgctl-dsm-dark-mode.service` must show
  `/usr/local/bin/darkmode-boot-guard.sh`. If not, re-run `install-darkmode-guard.sh`
  (drop-in path: `/etc/systemd/system/pkgctl-dsm-dark-mode.service.d/override.conf`).
- If the guard runs but rebuilds: check `guard.stamp` exists and `ui/status.json` contains
  `"state":"ok"`. After a DSM update or package update the stamp legitimately changes and one
  rebuild happens. After a manual rebuild run `/usr/local/bin/darkmode-boot-guard.sh --mark`.
- `systemctl is-active pkgctl-QuickConnect` → `unknown` is normal (there is no such unit;
  QuickConnect is installed and stopped).

**SynologyApplicationService notification unit failing**
- Install the drop-in: `sh scripts/nas/install-sas-notification-fix.sh`; confirm
  `/etc/systemd/system/pkg-SynologyApplicationService-notification_send.service.d/override.conf`
  exists and `ExecStart` points at
  `/var/packages/SynologyApplicationService/target/tools/notification_send`.
- `libsynorelayd.so.7` errors mean QuickConnect is missing: `synopkg install QuickConnect &&
  synopkg stop QuickConnect`.

**Tailscale unit fails**
- `journalctl -u tailscaled`: `/dev/net/tun` missing → the unit creates it with `mknod c 10
  200`; `modprobe tun` must succeed (tun is built as a module on DSM 4.4). Binaries must be
  executable in `/usr/local/tailscale`. CLI must use `--socket=/run/tailscale/tailscaled.sock`.

## Tools, serial, SSH

**`/tmp/...: not found` after a reboot**
- `/tmp` is tmpfs. Re-upload helpers or keep the repo on `/volume1/px4`.

**Serial log empty or `Access is denied` on COM7**
- Wiring, pinout and terminal settings are in `07-serial-console.md` (3.3 V TTL, 115200 8N1,
  TX/RX crossed for a USB-TTL adapter, not crossed for an Arduino held in reset).
- Only one process can own the serial port: make sure no old `serial_daemon.py` is running
  (stop it with its task manager / kill the python process) before starting a new one.
- Opening the port resets the Arduino (~2.5 s); start the daemon before rebooting the NAS.
- `reboot_watch.py` may print `SSH AUTH OK` too early if sshd is still up during shutdown:
  it only probes SSH after `Linux version` appears in the log.

**GRUB serial CLI ignores or garbles commands**
- GRUB's serial driver drops characters sent at full speed. Use `grub_ctl.py` (sends at 30
  ms/char via `SLOW:`) or write `SLOW:30:your command\r` to `cmd.txt`.

**SSH helpers**
- DSM 7 disables SFTP for normal users; `ssh_put.py`/`ssh_get.py` use exec + base64 chunks.
  Local paths for `ssh_put.py`/`ssh_get.py` should be normal Windows paths
  (`C:/...`), not Git-Bash `/tmp/...` (Windows Python resolves `/tmp` to `C:\tmp`). With Git
  Bash also `export MSYS_NO_PATHCONV=1`.
- `ssh_run.py --sudo` wraps the command in `sudo -S`; the password comes from `PX4_SUDO_PASS`
  (defaults to `PX4_PASS`).

**DSM command quirks met while building this**
- No `pgrep`, `strings`, `dumpe2fs`, `partprobe` (use `debugfs -R stats`, `debugfs -R ls`,
  `blockdev --rereadpt`, `mknod` from `/sys/class/block/<dev>/dev`).
- journald is volatile: logs are lost on reboot — read `journalctl` before rebooting.
- `/dev/synoboot1` (FAT32) cannot be mounted with `mount -t vfat` on this kernel; use
  `fat_grub.py`.
- `systemctl is-active pkgctl-QuickConnect` → `unknown` is expected (see above).
