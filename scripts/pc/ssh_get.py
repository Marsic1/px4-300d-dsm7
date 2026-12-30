#!/usr/bin/env python3
"""Download a file (or the stdout of a command) from the PX4-300D, binary safe.

Usage:
  python ssh_get.py <remote-path> <local>
  python ssh_get.py --sudo <remote-path> <local>
  python ssh_get.py --sudo --cmd "<shell command>" <local>
Example (read grub.cfg from the FAT partition without mounting it):
  python ssh_get.py --sudo --cmd "python3 /tmp/fat_grub.py cat /grub.cfg" grub.cfg
"""
import shlex
import sys
import px4common


def main():
    args = sys.argv[1:]
    use_sudo = False
    use_cmd = False
    while args and args[0] in ("--sudo", "--cmd"):
        if args[0] == "--sudo":
            use_sudo = True
        else:
            use_cmd = True
        args = args[1:]
    if len(args) != 2:
        sys.exit('usage: ssh_get.py [--sudo] [--cmd] <remote-path | "command"> <local>')
    remote, local = args
    cmd = remote if use_cmd else "cat " + shlex.quote(remote)
    if use_sudo:
        cmd = px4common.sudo(cmd)
    c = px4common.connect()
    stdin, stdout, stderr = c.exec_command(cmd, timeout=600)
    data = stdout.read()
    rc = stdout.channel.recv_exit_status()
    c.close()
    open(local, "wb").write(data)
    print("downloaded", remote, "->", local, len(data), "bytes rc=", rc)


if __name__ == "__main__":
    main()
