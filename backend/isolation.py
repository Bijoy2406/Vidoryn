"""Linux Landlock restrictions inherited by yt-dlp, Node and media tools."""

import ctypes
import os
import platform
import resource
import shutil
import sys
from pathlib import Path

from policy import JOB_TIMEOUT, MAX_SIZE

# Linux UAPI syscall numbers common to x86-64 and arm64.
CREATE, ADD, RESTRICT = 444, 445, 446
EXEC, WRITE, READ, LIST = 1, 2, 4, 8
FS_MASK = (1 << 15) - 1  # ABI 3 through TRUNCATE
CONNECT_TCP = 2
libc = ctypes.CDLL(None, use_errno=True)


def syscall(number, *args):
    result = libc.syscall(number, *args)
    if result < 0:
        raise OSError(ctypes.get_errno(), "Worker isolation unavailable")
    return result


def check():
    if platform.machine() not in {"x86_64", "aarch64"} or syscall(CREATE, 0, 0, 1) < 4:
        raise RuntimeError("ClipHarbor needs Linux with Landlock ABI 4 or later")


def restrict(folder, port):
    check()
    os.umask(0o077)
    for key, value in [
        (resource.RLIMIT_FSIZE, MAX_SIZE),
        # CPU time is cumulative across decoder and encoder threads.
        # The supervisor enforces the independent wall-clock deadline.
        (resource.RLIMIT_CPU, JOB_TIMEOUT * 4),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NOFILE, 256),
    ]:
        _, hard = resource.getrlimit(key)
        if hard != resource.RLIM_INFINITY:
            value = min(hard, value)
        resource.setrlimit(key, (value, value))
    attrs = (ctypes.c_uint64 * 2)(FS_MASK, 3)
    rules = syscall(CREATE, ctypes.byref(attrs), ctypes.sizeof(attrs), 0)

    def allow(path, rights):
        path = Path(path)
        if not path.exists():
            return
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        try:
            rule = (ctypes.c_uint64 * 2)(rights, fd)
            syscall(ADD, rules, 1, ctypes.byref(rule), 0)
        finally:
            os.close(fd)

    try:
        for path in (
            "/usr/lib",
            "/usr/lib64",
            "/lib",
            "/lib64",
            "/usr/local/lib",
            "/usr/share",
            Path(sys.prefix) / "lib",
            "/etc/ssl",
        ):
            allow(path, READ | LIST | EXEC)
        for path in (
            "/etc/ld.so.cache",
            "/etc/localtime",
            "/etc/hosts",
            "/etc/nsswitch.conf",
            "/etc/resolv.conf",
            "/etc/ssl/openssl.cnf",
            "/dev/urandom",
            "/dev/random",
        ):
            allow(path, READ)
        for name in ("node", "ffmpeg", "ffprobe"):
            allow(shutil.which(name), READ | EXEC)
        allow("/dev/null", READ | WRITE)
        allow(folder, FS_MASK & ~EXEC)
        net = (ctypes.c_uint64 * 2)(CONNECT_TCP, port)
        syscall(ADD, rules, 2, ctypes.byref(net), 0)
        if libc.prctl(38, 1, 0, 0, 0):  # PR_SET_NO_NEW_PRIVS
            raise OSError(ctypes.get_errno(), "Cannot drop privileges")
        syscall(RESTRICT, rules, 0)
    finally:
        os.close(rules)

    def guard(event, args):
        if event == "socket.connect" and args[1] != ("127.0.0.1", port):
            raise PermissionError("Direct connection denied")

    sys.addaudithook(guard)
