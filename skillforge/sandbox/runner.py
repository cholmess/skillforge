"""Run untrusted policy code in an isolated subprocess.

Layers (outermost is the real boundary):
  1. OS sandbox
       macOS: sandbox-exec profile: no network, writes only to a fresh temp dir,
              no reads of prereg/ or runs/ (test seeds and other arms' outputs).
       Linux: bubblewrap (bwrap): new user/net/pid/ipc namespaces (no network), the filesystem
              read-only, $HOME and /tmp hidden behind empty tmpfs except the repo and the Python
              install, prereg/ and runs/ hidden, writes only to a fresh temp dir; RLIMIT_AS caps
              memory; the child then installs a seccomp filter (sandbox/seccomp.py) that blocks
              creating processes. `unshare` alone is NOT accepted: it isolates the network only.
  2. Resource limits: wall-clock timeout and an RSS watchdog (macOS ignores RLIMIT_AS,
     verified in Phase 0), both kill the whole process group.
  3. Minimal environment: no API keys or other secrets reach the child.
  4. In-process: restricted builtins + import allowlist (child.py) and an AST pre-check.

A crash, timeout, memory kill, rejected import or malformed output => ok=False.
Callers turn ok=False into an invalid EvalResult scoring 0.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import psutil

from skillforge import REPO_ROOT
from skillforge.sandbox.static_check import check_policy_code

Backend = Literal["sandbox-exec", "bwrap", "none"]
ErrorKind = Literal["static_check", "import", "timeout", "memory", "crash", "driver", "bad_output"]

SANDBOX_EXEC = "/usr/bin/sandbox-exec"


@dataclass
class SandboxLimits:
    timeout_s: float = 60.0
    memory_mb: int = 1024
    allowed_imports: list[str] = field(default_factory=lambda: ["math", "collections", "heapq", "itertools", "numpy"])
    extra_allowed_modules: list[str] = field(default_factory=list)
    required_class: str | None = "Policy"


@dataclass
class SandboxResult:
    ok: bool
    result: Any = None
    error_kind: ErrorKind | None = None
    error: str | None = None
    elapsed_s: float = 0.0
    peak_rss_mb: float = 0.0
    backend: Backend = "none"
    stderr_tail: str = ""


def detect_backend() -> Backend:
    if sys.platform == "darwin" and os.path.exists(SANDBOX_EXEC):
        return "sandbox-exec"
    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        try:
            r = subprocess.run(["bwrap", *_BWRAP_BASE, "true"], capture_output=True, timeout=10)
            if r.returncode == 0:
                return "bwrap"
        except Exception:
            pass
    return "none"


# Namespaces and a read-only view of the whole filesystem; _bwrap_cmd layers the rest on top.
_BWRAP_BASE = ["--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]


def _bwrap_cmd(workdir: str) -> list[str]:
    """bwrap applies mounts in order, so later mounts override earlier ones:
    hide $HOME and /tmp, re-expose what the child needs (read-only), hide prereg/ and runs/
    again (they sit inside the repo), then give the child its writable workdir."""
    args = ["bwrap", *_BWRAP_BASE]
    home = os.path.realpath(os.path.expanduser("~"))
    for hidden in (home, "/tmp"):
        if hidden != "/" and os.path.isdir(hidden):
            args += ["--tmpfs", hidden]
    for root in _readable_roots():
        if os.path.isdir(root):
            args += ["--ro-bind", root, root]
    for d in ("prereg", "runs"):
        p = os.path.realpath(REPO_ROOT / d)
        if os.path.isdir(p):
            args += ["--tmpfs", p]
    wd = os.path.realpath(workdir)
    args += ["--bind", wd, wd, "--chdir", wd, "--"]
    return args


def _sb_quote(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _readable_roots() -> list[str]:
    """Directories under $HOME the child legitimately needs: the repo (incl. .venv) and the
    Python installation(s) the venv points at (uv keeps them under ~/.local/share/uv)."""
    roots = {os.path.realpath(REPO_ROOT), os.path.realpath(sys.prefix), os.path.realpath(sys.base_prefix)}
    roots.add(os.path.realpath(os.path.dirname(os.path.dirname(os.path.realpath(sys.executable)))))
    roots |= _interpreter_link_roots(sys.executable)
    return sorted(roots)


def _interpreter_link_roots(executable: str) -> set[str]:
    """The install root (<root>/bin/python) of every hop in the interpreter's symlink chain,
    unresolved. uv >= 0.8 links a venv's python through a minor-version directory symlink
    (cpython-3.11-linux... -> cpython-3.11.18-linux...); binding only the resolved path leaves
    that link dangling inside the sandbox and the child cannot exec its interpreter."""
    out: set[str] = set()
    p = os.path.abspath(executable)
    for _ in range(16):  # symlink loops are bounded
        out.add(os.path.dirname(os.path.dirname(p)))
        if not os.path.islink(p):
            break
        t = os.readlink(p)
        p = os.path.normpath(t if os.path.isabs(t) else os.path.join(os.path.dirname(p), t))
    return out


def _macos_profile(workdir: str) -> str:
    """SBPL: the last matching rule wins, so broad denies come first and exceptions after."""
    home = os.path.realpath(os.path.expanduser("~"))
    deny_read = [os.path.realpath(REPO_ROOT / d) for d in ("prereg", "runs")]
    rules = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        "(deny process-fork)",  # no subprocesses: os.system / subprocess fail
        "(deny file-write*)",
        f"(allow file-write* (subpath {_sb_quote(os.path.realpath(workdir))}))",
        '(allow file-write* (literal "/dev/null") (regex #"^/dev/fd/"))',
        # Nothing in the user's home (ssh keys, cloud credentials, other projects) is readable,
        # except what the child needs to run. Errors from policy code flow back to the model
        # via run_dev, so anything readable could leak into a prompt.
        # Only file *contents* are denied; metadata lookups (stat) stay allowed because
        # resolving the venv's python symlink needs them on every directory along the path.
        f"(deny file-read-data (subpath {_sb_quote(home)}))",
    ]
    rules += [f"(allow file-read-data (subpath {_sb_quote(p)}))" for p in _readable_roots()]
    rules += [f"(allow file-read-data (subpath {_sb_quote(os.path.realpath(workdir))}))"]
    # Must name the same operation as the allows above: a `file-read-data` rule outranks a
    # `file-read*` wildcard regardless of order (verified: a wildcard deny here was ignored).
    rules += [f"(deny file-read-data (subpath {_sb_quote(p)}))" for p in deny_read]
    return "\n".join(rules)


def _child_env(workdir: str) -> dict[str, str]:
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": workdir,
        "TMPDIR": workdir,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "LANG": "C.UTF-8",
    }


def run_policy(
    code: str,
    driver: str,
    args: dict[str, Any] | None = None,
    limits: SandboxLimits | None = None,
    backend: Backend | None = None,
    require_isolation: bool = True,
    _skip_static_check: bool = False,  # tests only: exercise the runtime guards directly
) -> SandboxResult:
    """Run `driver(policy_module, args)` in a sandboxed child. `driver` is 'module:function'."""
    limits = limits or SandboxLimits()
    backend = backend or detect_backend()
    if backend == "none" and require_isolation:
        raise RuntimeError(
            "No OS-level sandbox available (need macOS sandbox-exec, or Linux bubblewrap: apt install bubblewrap). "
            "Pass require_isolation=False only for local debugging."
        )

    chk = check_policy_code(code, limits.allowed_imports, limits.extra_allowed_modules, limits.required_class)
    if not chk.ok and not _skip_static_check:
        return SandboxResult(False, error_kind="static_check", error="\n".join(chk.errors), backend=backend)

    nonce = secrets.token_hex(16)
    job = {
        "nonce": nonce,
        "code": code,
        "driver": driver,
        "args": args or {},
        "allowed_imports": limits.allowed_imports,
        "extra_allowed_modules": limits.extra_allowed_modules,
    }

    workdir = tempfile.mkdtemp(prefix="sf-sbx-")
    # Put the repo root on the path explicitly instead of relying on the editable-install .pth:
    # on macOS that .pth can carry the `hidden` file flag, which Python 3.11 then skips.
    bootstrap = (
        f"import sys; sys.path.insert(0, {str(REPO_ROOT)!r}); "
        "from skillforge.sandbox.child import main; main()"
    )
    cmd = [sys.executable, "-I", "-B", "-c", bootstrap]
    preexec = None
    if backend == "sandbox-exec":
        cmd = [SANDBOX_EXEC, "-p", _macos_profile(workdir)] + cmd
    elif backend == "bwrap":
        cmd = _bwrap_cmd(workdir) + cmd
        mem = limits.memory_mb * 2**20

        def preexec():  # pragma: no cover - linux only
            import resource

            resource.setrlimit(resource.RLIMIT_AS, (mem, mem))

    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=workdir,
        env=_child_env(workdir),
        start_new_session=True,  # own process group, so we can kill everything
        preexec_fn=preexec,
    )

    killed: dict[str, Any] = {"reason": None, "peak_mb": 0.0}
    done = threading.Event()

    def watchdog() -> None:
        try:
            ps = psutil.Process(proc.pid)
        except psutil.Error:
            return
        while not done.is_set():
            if time.monotonic() - t0 > limits.timeout_s:
                killed["reason"] = "timeout"
                break
            try:
                rss = ps.memory_info().rss + sum(c.memory_info().rss for c in ps.children(recursive=True))
            except psutil.Error:
                rss = 0
            killed["peak_mb"] = max(killed["peak_mb"], rss / 2**20)
            if rss > limits.memory_mb * 2**20:
                killed["reason"] = "memory"
                break
            done.wait(0.02)
        if killed["reason"]:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    wd = threading.Thread(target=watchdog, daemon=True)
    wd.start()
    try:
        out, err = proc.communicate(json.dumps(job).encode())
    finally:
        done.set()
        wd.join(timeout=2)
        shutil.rmtree(workdir, ignore_errors=True)
    elapsed = round(time.monotonic() - t0, 3)

    base = dict(elapsed_s=elapsed, peak_rss_mb=round(killed["peak_mb"], 1), backend=backend,
                stderr_tail=err.decode(errors="replace")[-2000:])

    if killed["reason"] == "timeout":
        return SandboxResult(False, error_kind="timeout", error=f"timed out after {limits.timeout_s}s", **base)
    if killed["reason"] == "memory":
        return SandboxResult(False, error_kind="memory", error=f"exceeded {limits.memory_mb} MB", **base)
    if proc.returncode != 0 and proc.returncode is not None and proc.returncode < 0:
        sig = -proc.returncode
        kind: ErrorKind = "memory" if sig == signal.SIGKILL else "crash"
        return SandboxResult(False, error_kind=kind, error=f"child killed by signal {sig}", **base)

    payload = None
    for line in out.decode(errors="replace").splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("nonce") == nonce:
            payload = obj
    if payload is None:
        return SandboxResult(False, error_kind="bad_output",
                             error=f"no result from child (exit code {proc.returncode})", **base)
    if not payload.get("ok"):
        return SandboxResult(False, error_kind=payload.get("error_kind", "crash"), error=payload.get("error"), **base)
    return SandboxResult(True, result=payload.get("result"), **base)
