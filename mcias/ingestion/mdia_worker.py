"""Private offline child; launched without user config or inherited secrets."""
import ctypes
import errno
import json
import resource
import sys
from pathlib import Path

def deny_network():
    """Apply an inheritable kernel filter before reading or importing anything."""
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_load.argtypes = lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("cannot initialize offline guard")
    try:
        deny = 0x00050000 | errno.EPERM  # SCMP_ACT_ERRNO(EPERM)
        for name in (b"socket", b"socketpair", b"connect", b"sendto", b"sendmsg", b"sendmmsg",
                     b"socketcall", b"io_uring_setup", b"io_uring_enter", b"io_uring_register"):
            syscall = lib.seccomp_syscall_resolve_name(name)
            if lib.seccomp_rule_add(ctx, deny, syscall, 0) < 0:
                raise RuntimeError("cannot add offline rule")
        if lib.seccomp_load(ctx) < 0:
            raise RuntimeError("cannot activate offline guard")
    finally:
        lib.seccomp_release(ctx)

def main():
    deny_network()
    work, max_pages = Path(sys.argv[1]), int(sys.argv[2])
    resource.setrlimit(resource.RLIMIT_FSIZE, (20 * 1024 * 1024, 20 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (19, 20))
    resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024 * 1024, 1024 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.path.insert(0, str(work / "mdia-source"))
    from mdia.pipeline import process_job
    from mdia.store import Store
    from pypdf import PdfReader
    from io import BytesIO

    data = sys.stdin.buffer.read(20 * 1024 * 1024 + 1)
    if not data.startswith(b"%PDF-") or len(data) > 20 * 1024 * 1024:
        raise ValueError("PDF input out of bounds")
    original = PdfReader(BytesIO(data), strict=True)
    if original.is_encrypted or not 1 <= len(original.pages) <= max_pages:
        raise ValueError("PDF pages out of bounds or encrypted")
    for page in original.pages:
        for box in (page.mediabox, page.cropbox):
            width, height = float(box.width), float(box.height)
            if not (0 < width <= 1440 and 0 < height <= 1440 and width * height <= 800000):
                raise ValueError("PDF page geometry out of bounds")
        if float(page.user_unit) != 1:
            raise ValueError("nonstandard PDF unit")
    store = Store(work / "scratch")
    job_id = store.create("document.pdf", data)
    payload = process_job(store, job_id, ocr_mode="auto", lang="ara+eng")
    if payload is None:
        raise RuntimeError("MDIA extraction failed")
    json.dump(payload, sys.stdout, ensure_ascii=True, allow_nan=False)

if __name__ == "__main__":
    main()
