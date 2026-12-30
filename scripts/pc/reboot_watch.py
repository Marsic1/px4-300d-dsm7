#!/usr/bin/env python3
"""Reboot the PX4-300D over SSH and time the boot from the serial log.

Requires serial_daemon.py running (it owns the serial port and writes the log).
Prints every boot marker (GNU GRUB, Loading Arc Kernel, ...) with timestamps and
the time until SSH accepts a login.  SSH is only probed after the kernel has
started ("Linux version" in the log) because DSM's shutdown leaves sshd
answering for a while.

Environment: PX4_HOST, PX4_USER, PX4_PASS, PX4_SUDO_PASS, PX4_SSH_KEY
             PX4_SERIAL_LOG (default serial.log)
"""
import os
import re
import sys
import time

import px4common

LOG = os.environ.get("PX4_SERIAL_LOG", "serial.log")


def logsize():
    return os.path.getsize(LOG) if os.path.exists(LOG) else 0


def read_from(off):
    with open(LOG, "rb") as f:
        f.seek(off)
        return f.read()


def ssh_ok(timeout=6):
    try:
        c = px4common.connect(timeout=timeout)
        c.close()
        return True
    except Exception:
        return False


def main():
    t0 = time.time()
    off = logsize()
    print("serial.log offset", off, flush=True)
    time.sleep(1)
    try:
        c = px4common.connect(timeout=15)
        c.exec_command(px4common.sudo("reboot"), timeout=10)
        time.sleep(1)
        c.close()
    except Exception as e:
        print("reboot issued (conn closed):", type(e).__name__, flush=True)
    print("reboot sent at +%.1fs" % (time.time() - t0), flush=True)

    markers = [b"GNU GRUB", b"Loading Arc Kernel", b"Loading Arc Initramfs",
               b"Booting...", b"Linux version", b"kexec", b"RAMDISK",
               b"EXT4-fs (md0)", b"Freeing unused kernel", b"login:"]
    seen = set()
    buf = b""
    ssh_t = None
    last_ssh = 0.0
    deadline = t0 + 420
    while time.time() < deadline:
        data = read_from(off)
        if data:
            off += len(data)
            buf += data
            for m in markers:
                if m not in seen and m in buf:
                    seen.add(m)
                    print("+%6.1fs  MARKER %s" % (time.time() - t0, m.decode()), flush=True)
            buf = buf[-200000:]
        if ssh_t is None and b"Linux version" in seen and time.time() - last_ssh > 3:
            last_ssh = time.time()
            if ssh_ok():
                ssh_t = time.time() - t0
                print("+%6.1fs  SSH AUTH OK" % ssh_t, flush=True)
                break
        time.sleep(0.2)
    print("done, ssh_t =", ssh_t, flush=True)


if __name__ == "__main__":
    main()
