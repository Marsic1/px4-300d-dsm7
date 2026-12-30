# ARC 1.4.8-microcode configuration (ARC1, FAT32)

`user-config.yml.example` is the `/user-config.yml` that ARC 1.4.8-microcode reads from the
FAT partition `ARC1` (`/dev/synoboot1`, visible in ARC Config Mode) for the PX4-300D, with
only the unit-specific values replaced by placeholders:

| Key | Value in the example | Change to |
|---|---|---|
| `sn` | `2080SBRM0000M` | a DS423+ serial (ARC Config Mode can generate one); the placeholder is not valid |
| `eth0` / `eth1` | `001122334455` / `001122334454` | your two NIC MACs without colons |
| `keymap` | `it` | your console keymap |
| `time` | Europe/Rome | your region/timezone |

Everything else is the tested configuration (model DS423+, geminilake, DSM 7.2.2-72806,
`bootipwait 0`, `loglevel 0`, `directboot false`, `kernelload power`, 4 SATA drives, 2 NICs,
satadom, modblacklist `evbug,cdc_ether`).

## Reading / writing it without mounting ARC1

```sh
# read the live file from the NAS (root)
python3 scripts/nas/fat_grub.py cat /user-config.yml
# write your edited file
python3 scripts/nas/fat_grub.py write /user-config.yml my-user-config.yml
```

The easiest way to create a working config is still ARC's own Config Mode (`http://<nas>:7080`,
login `root` / `arc`) — it writes `user-config.yml`, `cmdline.yml` and the other ARC1 files
consistently. Use the example as a checklist or to pre-fill a stick.

`grub.cfg.*` in the parent directory are the ARC 1.4.8 GRUB configurations:

- `grub.cfg.arc148-stock` — as shipped by ARC 1.4.8 (5119 bytes)
- `grub.cfg.arc148-quiet` — stock + quiet patch (5119 bytes, timeout 1, `loglevel=0`)
- `grub.cfg.arc148-sata-arcboot` — quiet + ARCBOOT preference block (5395 bytes, sha256
  `e3970cccb8a38460c3e1874ad31ba7b0ead0a12a2f9e2702619fcfaa645916e3`)

`python3 scripts/nas/fat_grub.py selftest` checks the patch logic against these three files
without touching a device.
