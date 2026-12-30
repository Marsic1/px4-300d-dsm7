#!/usr/bin/env python3
"""Shared settings/helpers for the PC-side PX4-300D scripts.

Everything is configured through environment variables:

  PX4_HOST       NAS address (required), e.g. 192.168.1.50
  PX4_USER       DSM admin user (default: admin)
  PX4_PASS       DSM password (or leave empty and use PX4_SSH_KEY)
  PX4_SUDO_PASS  password for sudo (default: same as PX4_PASS)
  PX4_SSH_KEY    optional path to a private key (password auth is not used then)

Requires: pip install paramiko   (plus pyserial for serial_daemon.py)
"""
import os
import shlex
import sys


def cfg():
    host = os.environ.get("PX4_HOST", "").strip()
    if not host:
        sys.exit("PX4_HOST is not set (e.g. export PX4_HOST=192.168.1.50)")
    user = os.environ.get("PX4_USER", "admin")
    pw = os.environ.get("PX4_PASS", "")
    sudo_pw = os.environ.get("PX4_SUDO_PASS", pw)
    key = os.environ.get("PX4_SSH_KEY", "")
    return host, user, pw, sudo_pw, key


def connect(timeout=15):
    """Open a paramiko SSHClient to the NAS."""
    import paramiko

    host, user, pw, _sudo_pw, key = cfg()
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    kw = dict(hostname=host, username=user, timeout=timeout,
              banner_timeout=timeout + 5, auth_timeout=timeout + 5)
    if key:
        kw["key_filename"] = key
        kw["look_for_keys"] = True
        kw["allow_agent"] = True
    else:
        kw["password"] = pw
        kw["look_for_keys"] = False
        kw["allow_agent"] = False
    c.connect(**kw)
    return c


def sudo(cmd):
    """Return a remote shell command that runs `cmd` as root via sudo -S."""
    _host, _user, _pw, sudo_pw, _key = cfg()
    return "printf '%s\\n' %s | sudo -S -p '' sh -c %s" % (
        shlex.quote(sudo_pw), shlex.quote(sudo_pw), shlex.quote(cmd))
