"""Linux-only: a seccomp filter that stops the sandbox child from creating processes.

Installed by the child after its trusted imports and before any policy code runs. It blocks:
  - execve / execveat (running any other program);
  - fork / vfork, and clone without CLONE_THREAD (new processes), with EPERM;
  - clone3 with ENOSYS, so libc falls back to clone, whose flags the filter can inspect.
Threads (clone with CLONE_THREAD) stay allowed, since the interpreter and numpy may use them.

macOS does not need this: the sandbox-exec profile already denies process-fork.
"""

from __future__ import annotations

import ctypes
import errno
import platform

PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2

SECCOMP_RET_ALLOW = 0x7FFF0000
SECCOMP_RET_ERRNO = 0x00050000

AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}

# Syscall numbers per architecture.
SYSCALLS = {
    "x86_64": {"deny": [57, 58, 59, 322], "clone": 56, "clone3": 435},  # fork, vfork, execve, execveat
    "aarch64": {"deny": [221, 281], "clone": 220, "clone3": 435},       # execve, execveat (no fork/vfork)
}
CLONE_THREAD = 0x00010000

# Classic BPF opcodes.
LD_W_ABS = 0x20
JEQ_K = 0x15
JSET_K = 0x45
RET_K = 0x06

# Offsets in struct seccomp_data: nr (u32) at 0, arch (u32) at 4, args[0] (u64) at 16.
# arg0 low word sits at 16 on little-endian (both supported architectures).
OFF_NR, OFF_ARCH, OFF_ARG0_LO = 0, 4, 16


class SockFilter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]


class SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(SockFilter))]


def build_program(machine: str) -> list[tuple[int, int, int, int]]:
    """Return (code, jt, jf, k) instructions. Jump offsets are relative to the next instruction."""
    arch = AUDIT_ARCH[machine]
    sc = SYSCALLS[machine]
    deny = sc["deny"]

    prog: list[list] = []  # entries may hold label names until resolved
    labels: dict[str, int] = {}

    def emit(code, jt=0, jf=0, k=0):
        prog.append([code, jt, jf, k])

    def label(name):
        labels[name] = len(prog)

    emit(LD_W_ABS, k=OFF_ARCH)
    emit(JEQ_K, jt=0, jf="eperm", k=arch)  # syscalls through a foreign ABI (e.g. int 0x80) are refused
    emit(LD_W_ABS, k=OFF_NR)
    for nr in deny:
        emit(JEQ_K, jt="eperm", jf=0, k=nr)
    emit(JEQ_K, jt="enosys", jf=0, k=sc["clone3"])
    emit(JEQ_K, jt="clone", jf=0, k=sc["clone"])
    label("allow")
    emit(RET_K, k=SECCOMP_RET_ALLOW)
    label("clone")
    emit(LD_W_ABS, k=OFF_ARG0_LO)
    emit(JSET_K, jt=0, jf="eperm", k=CLONE_THREAD)  # BPF only jumps forward: allow is repeated
    emit(RET_K, k=SECCOMP_RET_ALLOW)
    label("eperm")
    emit(RET_K, k=SECCOMP_RET_ERRNO | errno.EPERM)
    label("enosys")
    emit(RET_K, k=SECCOMP_RET_ERRNO | errno.ENOSYS)

    out = []
    for i, (code, jt, jf, k) in enumerate(prog):
        def rel(t):
            if isinstance(t, str):
                d = labels[t] - (i + 1)
                if not 0 <= d <= 255:
                    raise ValueError(f"bad jump to {t}")
                return d
            return t
        out.append((code, rel(jt), rel(jf), k))
    return out


def install() -> None:
    """Install the filter in the current process. Raises OSError if the kernel refuses."""
    machine = platform.machine()
    if machine not in SYSCALLS:
        raise OSError(f"seccomp filter not defined for architecture {machine!r}")
    insns = build_program(machine)
    arr = (SockFilter * len(insns))(*[SockFilter(*ins) for ins in insns])
    fprog = SockFprog(len(insns), ctypes.cast(arr, ctypes.POINTER(SockFilter)))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        e = ctypes.get_errno()
        raise OSError(e, f"prctl(NO_NEW_PRIVS) failed: {errno.errorcode.get(e, e)}")
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(fprog), 0, 0) != 0:
        e = ctypes.get_errno()
        raise OSError(e, f"prctl(SECCOMP) failed: {errno.errorcode.get(e, e)}")
