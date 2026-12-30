#!/usr/bin/env python3
"""Upload a local file to the PX4-300D in base64 chunks.

Usage: python ssh_put.py <local> <remote>
DSM 7 has SFTP disabled for normal users and big `cat > file` heredocs over the
exec channel drop bytes, so the file is appended chunk by chunk and verified.
Remember that /tmp is a tmpfs and is wiped on reboot: re-upload helpers after a
reboot, or keep them under /volume1.
"""
import base64
import shlex
import sys
import px4common

CHUNK = 45000  # raw bytes per chunk -> ~60 KB base64 argument


def run(c, cmd):
    stdin, stdout, stderr = c.exec_command(cmd, timeout=120)
    rc = stdout.channel.recv_exit_status()
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    return rc, out, err


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: ssh_put.py <local> <remote>")
    local, remote = sys.argv[1], sys.argv[2]
    rq = shlex.quote(remote)
    data = open(local, "rb").read()
    c = px4common.connect()
    rc, out, err = run(c, "rm -f %s" % rq)
    n = 0
    for i in range(0, len(data), CHUNK):
        b64 = base64.b64encode(data[i:i + CHUNK]).decode()
        rc, out, err = run(c, "printf '%%s' '%s' | base64 -d >> %s" % (b64, rq))
        if rc != 0:
            print("FAILED at chunk", n, err)
            sys.exit(1)
        n += 1
    rc, out, err = run(c, "wc -c < %s" % rq)
    print("uploaded %s (%d bytes) in %d chunks; remote size: %s" % (
        remote, len(data), n, out.strip()))
    c.close()


if __name__ == "__main__":
    main()
