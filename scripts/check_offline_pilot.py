"""Run trusted Linux pilot checks without IP sockets; allow local Unix IPC."""
import argparse
import ctypes
import ctypes.util
import errno
import os
import socket
import stat
import sys


class ArgCompare(ctypes.Structure):
    _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int),
                ("datum_a", ctypes.c_uint64), ("datum_b", ctypes.c_uint64)]


def install_filter():
    """Fail closed if libseccomp or any required native rule is unavailable."""
    if sys.platform != "linux":
        raise RuntimeError("offline pilot guard requires Linux")
    name = ctypes.util.find_library("seccomp")
    if not name:
        raise RuntimeError("libseccomp unavailable")
    library = ctypes.CDLL(name)
    define = {
        "seccomp_init": ([ctypes.c_uint32], ctypes.c_void_p),
        "seccomp_release": ([ctypes.c_void_p], None),
        "seccomp_load": ([ctypes.c_void_p], ctypes.c_int),
        "seccomp_syscall_resolve_name": ([ctypes.c_char_p], ctypes.c_int),
        "seccomp_rule_add_array": (
            [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint,
             ctypes.POINTER(ArgCompare)], ctypes.c_int
        ),
    }
    for symbol, (args, result) in define.items():
        function = getattr(library, symbol)
        function.argtypes, function.restype = args, result

    for label in os.listdir("/proc/self/fd"):
        try:
            descriptor = int(label)
            if stat.S_ISSOCK(os.fstat(descriptor).st_mode):
                raise RuntimeError("refusing to start with an inherited socket")
        except OSError as exc:
            if exc.errno != errno.EBADF:
                raise

    allow = 0x7FFF0000  # SCMP_ACT_ALLOW
    reject = 0x00050000 | errno.EPERM  # SCMP_ACT_ERRNO
    context = library.seccomp_init(allow)
    if not context:
        raise RuntimeError("seccomp_init failed")
    try:
        non_unix = ArgCompare(0, 1, socket.AF_UNIX, 0)  # SCMP_CMP_NE
        for syscall in (b"socket", b"socketpair", b"io_uring_setup", b"socketcall"):
            number = library.seccomp_syscall_resolve_name(syscall)
            if number < 0 and syscall == b"socketcall":
                continue  # Legacy multiplexor unavailable on this architecture.
            if number < 0:
                raise RuntimeError(f"no native seccomp identifier for {syscall!r}")
            compare = ctypes.pointer(non_unix) if syscall in (b"socket", b"socketpair") else None
            result = library.seccomp_rule_add_array(context, reject, number, int(compare is not None), compare)
            if result != 0:
                raise OSError(-result, f"seccomp rule rejected for {syscall!r}")
        result = library.seccomp_load(context)
        if result != 0:
            raise OSError(-result, "seccomp_load failed")
    finally:
        library.seccomp_release(context)


def verify_filter():
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            with socket.socket(family):
                pass
        except OSError as exc:
            if exc.errno != errno.EPERM:
                raise
        else:
            raise RuntimeError(f"guard did not block socket family {family}")
    left, right = socket.socketpair(socket.AF_UNIX)
    with left, right:
        left.sendall(b"local")
        if right.recv(5) != b"local":
            raise RuntimeError("local IPC probe failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("a command is required after --")
    try:
        install_filter()
        verify_filter()
    except (OSError, RuntimeError, AttributeError) as exc:
        parser.exit(78, f"offline verification unavailable; command not run: {exc}\n")
    print("Offline guard: IPv4/IPv6 blocked and Unix IPC verified.", file=sys.stderr, flush=True)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
