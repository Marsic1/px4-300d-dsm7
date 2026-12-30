#!/usr/bin/env python3
"""Send commands to the GRUB serial console through serial_daemon.py.

serial_daemon.py must be running in another terminal/process (it owns the COM
port and the cmd.txt queue).  GRUB's serial console drops fast input, so commands
are sent at 30 ms/char via the SLOW: prefix.

Usage:
  python grub_ctl.py catch                 # spam 'c' at the GRUB menu, get grub> prompt
  python grub_ctl.py cmd "linux (hd1,gpt4)/bzImage-arc ..."   # send one command
  python grub_ctl.py cmd boot
"""
import os
import re
import sys
import time

LOG = os.environ.get("PX4_SERIAL_LOG", "serial.log")
CMD = os.environ.get("PX4_SERIAL_CMD", "cmd.txt")


def logsize():
    return os.path.getsize(LOG) if os.path.exists(LOG) else 0


def read_from(off):
    with open(LOG, "rb") as f:
        f.seek(off)
        return f.read()


def clean(b):
    t = b.decode("latin1", "replace").replace("\x00", "")
    t = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t)
    t = re.sub(r" {3,}", " | ", t)
    return t


def send_raw(b):
    with open(CMD + ".tmp", "wb") as f:
        f.write(b)
    os.replace(CMD + ".tmp", CMD)


def wait_for(off, marker, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        data = read_from(off)
        if marker in data:
            return data
        time.sleep(0.1)
    return read_from(off)


def catch():
    off = logsize()
    print("watching from", off, flush=True)
    t0 = time.time()
    while time.time() - t0 < 160:
        data = read_from(off)
        if b"GNU GRUB" in data:
            print("menu seen at %.1f" % (time.time() - t0), flush=True)
            send_raw(b"c" * 30)
            d = wait_for(off, b"grub>", timeout=6)
            if b"grub>" in d:
                print("GOT grub prompt", flush=True)
                return True
            print("no prompt; tail:", repr(clean(d)[-300:]), flush=True)
            return False
        time.sleep(0.1)
    print("timeout waiting for menu", flush=True)
    return False


def cmd(text, timeout=20, delay=30):
    off = logsize()
    payload = ("SLOW:%d:" % delay).encode() + text.encode() + b"\r"
    send_raw(payload)
    d = wait_for(off, b"grub> ", timeout=timeout)
    time.sleep(0.3)
    d = read_from(off)
    return d


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if sys.argv[1] == "catch":
        catch()
    else:
        print(clean(cmd(" ".join(sys.argv[2:]))))
