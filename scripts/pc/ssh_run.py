#!/usr/bin/env python3
"""Run a shell command on the PX4-300D over SSH.

Usage: python ssh_run.py [--sudo] "<command>"
Example:
  export PX4_HOST=192.168.1.50 PX4_USER=admin PX4_PASS=secret
  python ssh_run.py --sudo "cat /proc/cmdline"

Why paramiko and not ssh?  DSM 7 has SFTP disabled for non-root users and
Windows OpenSSH mangles some quoting; paramiko behaves the same everywhere.
"""
import sys
import px4common


def main():
    args = sys.argv[1:]
    use_sudo = False
    if args and args[0] == "--sudo":
        use_sudo = True
        args = args[1:]
    cmd = args[0] if args else "id"
    if use_sudo:
        cmd = px4common.sudo(cmd)
    c = px4common.connect()
    stdin, stdout, stderr = c.exec_command(cmd, timeout=600)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    rc = stdout.channel.recv_exit_status()
    sys.stdout.write(out)
    if err.strip():
        sys.stderr.write("--- stderr ---\n" + err)
    print("\n[rc=%d]" % rc)
    c.close()


if __name__ == "__main__":
    main()
