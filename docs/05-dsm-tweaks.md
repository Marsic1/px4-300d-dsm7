# 05 — DSM tweaks: boot time, package pruning, Tailscale

On the Atom D525 with 2 GB RAM, DSM 7.2.2 boots fine but slowly. These changes cut the time
to the web UI from ~6+ min to ~3–4 min and stop a CPU hog from running on every boot. None of
them touch DSM's system files: everything is in `/etc/systemd/system/*.d` drop-ins,
`/usr/local/*` or package states, so DSM updates keep them.

## 1. "Dark Mode for DSM" boot guard

Package: `dsm-dark-mode` (SynoCommunity). What it does badly on this NAS: on every start it
runs `darkgen.py`, which rebuilds the whole stylesheet (`style.css`) using 90–100 % of one
Atom core for 1–3.5 minutes. On every stop it rewrites the stylesheet to the "off" variant,
so the next boot rebuilds it again. Reboots therefore always paid the rebuild.

Files:
- `systemd/darkmode-boot-guard.sh` → `/usr/local/bin/darkmode-boot-guard.sh`
- `systemd/darkmode-override.conf` → `/etc/systemd/system/pkgctl-dsm-dark-mode.service.d/override.conf`

```ini
[Service]
ExecStart=
ExecStart=/usr/local/bin/darkmode-boot-guard.sh
ExecStop=
ExecStop=/usr/local/bin/darkmode-boot-guard.sh --stop
```

Behaviour:
- **start**: computes a stamp from `md5(/etc/VERSION + /etc.defaults/VERSION)` and
  `md5(version= line of /var/packages/dsm-dark-mode/INFO)`, compared with
  `/var/packages/dsm-dark-mode/var/guard.stamp`. If `ui/style.css` exists, `ui/status.json`
  says `"state":"ok"` and the stamp matches → exit 0 (no rebuild). Otherwise write the stamp,
  touch the enabled flags and start `bin/darkmode-regen 30` as `sc-dsm-dark-mode` in the
  background.
- **stop**: if a `reboot.target`/`poweroff.target`/`halt.target`/`kexec.target`/`shutdown.target`
  job is active, only remove the enabled flags (keep the stylesheet so the next boot skips
  the rebuild). A real user stop runs `synopkgctl stop dsm-dark-mode` as before.
- `--mark`: write the current stamp without rebuilding (use after a manual regeneration).

Install: `sh scripts/nas/install-darkmode-guard.sh` (also runs `--mark` and prints the
effective `ExecStart`). Verify with `verify-state.sh`: `guard.stamp` exists and `status.json`
shows `"state":"ok"`.

## 2. Packages

Uninstalled (Package Center or `synopkg uninstall <name>`): **ScsiTarget, HybridShare,
ActiveInsight, SupportService, Python2** — unused on this NAS; each one is a boot service and
some pull Python/daemons.

**QuickConnect must stay installed but stopped.** Synology Application Service (Photos, Drive)
links against `libsynorelayd.so.7`, which only QuickConnect provides. After uninstalling it,
reinstall and stop it:

```sh
synopkg install QuickConnect
synopkg stop QuickConnect
```

The remaining package set on this NAS: FileStation, Node.js_v20, Node.js_v26, OAuthService,
QuickConnect, SMBService, SecureSignIn, StorageManager, SynoFinder, SynologyApplicationService,
SynologyDrive, SynologyPhotos, UniversalViewer, dsm-dark-mode.

## 3. Synology Application Service notification fix

Symptom: after QuickConnect is stopped/uninstalled, `pkg-SynologyApplicationService-notification_send.service`
fails; also starting SAS through `synopkgctl` deletes the `/usr/local/bin/notification_send`
symlink and the unit then cannot find the binary.

Drop-in `systemd/sas-notification_send-override.conf`:

```ini
[Service]
ExecStart=
ExecStart=/var/packages/SynologyApplicationService/target/tools/notification_send
```

Install: `sh scripts/nas/install-sas-notification-fix.sh` (copies the drop-in, daemon-reload,
restarts the unit if present).

## 4. Tailscale (optional)

Static binaries, no package needed: Tailscale **1.106.6** (`tailscale` and `tailscaled` from
`tailscale_1.106.6_amd64.tgz`) in `/usr/local/tailscale/`, state in
`/usr/local/tailscale/tailscaled.state`.

Unit `systemd/tailscaled.service` → `/etc/systemd/system/tailscaled.service`:

```ini
[Unit]
Description=Tailscale node agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStartPre=/sbin/modprobe tun
ExecStartPre=/bin/mkdir -p /dev/net /run/tailscale
ExecStartPre=/bin/sh -c "test -c /dev/net/tun || mknod /dev/net/tun c 10 200"
ExecStart=/usr/local/tailscale/tailscaled --state=/usr/local/tailscale/tailscaled.state --socket=/run/tailscale/tailscaled.sock --port=41641
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Notes:
- DSM has no udev rule creating `/dev/net/tun`; the unit's `mknod c 10 200` handles it.
- `--socket=/run/tailscale/tailscaled.sock` keeps the CLI socket out of `/var/run` assumptions:
  `/usr/local/tailscale/tailscale --socket=/run/tailscale/tailscaled.sock status`.
- Login: `... up --authkey=tskey-...` (or `up` and open the printed URL). The LCD Network
  screen shows `TS <ip>` once `tailscale0` has an address.
- Not enabled in this repo by default; install manually as in `02-reproduce.md` §6.4.

## 5. Other DSM settings used here

- Static IP, SSH enabled, admin user in `administrators`.
- `dsm-dark-mode` installed from SynoCommunity and active; the guard only changes when it
  rebuilds.
- Time zone Europe/Rome, keymap `it` in ARC (change in `user-config.yml` for other regions).
