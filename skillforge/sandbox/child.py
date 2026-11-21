"""Sandbox child process. Run as `python -I -B -m skillforge.sandbox.child`.

Reads one JSON job from stdin:
    {"nonce", "code", "driver": "pkg.module:function", "args", "allowed_imports",
     "extra_allowed_modules"}

1. Imports the trusted driver (and therefore its heavy dependencies) first.
2. Executes the policy code as module `__policy__` with restricted builtins whose
   __import__ enforces the allowlist. Imports made by allowed libraries are unaffected.
3. Calls driver(policy_module, args) and writes {"nonce", "ok", ...} to the original
   stdout fd. fd 1 is redirected to stderr first, so prints by policy code cannot
   forge a result line.
"""

from __future__ import annotations

import builtins
import importlib
import json
import os
import sys
import traceback
import types

from skillforge.sandbox.static_check import BANNED_NAMES


def _restricted_builtins(allowed_top: set[str], prefixes: tuple[str, ...]) -> dict:
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level != 0:
            raise ImportError("relative imports are not allowed")
        ok = name.split(".")[0] in allowed_top or any(
            name == p or name.startswith(p + ".") for p in prefixes
        )
        if not ok:
            raise ImportError(f"import of '{name}' is not allowed in policy code")
        return real_import(name, globals, locals, fromlist, level)

    safe = {k: v for k, v in vars(builtins).items() if k not in BANNED_NAMES}
    safe["__import__"] = guarded_import
    return safe


def load_restricted(code: str, modname: str, filename: str, allowed_imports: list[str],
                    extra_allowed_modules: list[str]) -> types.ModuleType:
    """Execute untrusted source as a module with restricted builtins (used for policies and for
    a skill's validators.py). Raises whatever the code raises."""
    mod = types.ModuleType(modname)
    mod.__dict__["__builtins__"] = _restricted_builtins(set(allowed_imports), tuple(extra_allowed_modules))
    exec(compile(code, filename, "exec"), mod.__dict__)
    return mod


def main() -> None:
    job = json.loads(sys.stdin.read())
    nonce = job["nonce"]

    # Keep a private handle on the real stdout, then point fd 1 at stderr.
    result_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def emit(payload: dict) -> None:
        payload["nonce"] = nonce
        os.write(result_fd, (json.dumps(payload) + "\n").encode())

    try:
        mod_name, func_name = job["driver"].split(":")
        driver = getattr(importlib.import_module(mod_name), func_name)
        for m in job.get("extra_allowed_modules", []):
            importlib.import_module(m)  # preload trusted env types
    except Exception:
        emit({"ok": False, "error_kind": "driver", "error": traceback.format_exc(limit=5)})
        return

    # Linux: from here on no process can be created (macOS: the sandbox-exec profile does this).
    # Installed after the trusted imports and before any policy code runs.
    if sys.platform.startswith("linux"):
        try:
            from skillforge.sandbox import seccomp

            seccomp.install()
        except Exception:
            emit({"ok": False, "error_kind": "driver",
                  "error": "could not install the seccomp process filter:\n" + traceback.format_exc(limit=3)})
            return

    try:
        policy = load_restricted(job["code"], "__policy__", "<policy>", job["allowed_imports"],
                                 job.get("extra_allowed_modules", []))
    except ImportError as e:
        emit({"ok": False, "error_kind": "import", "error": str(e)})
        return
    except MemoryError:
        emit({"ok": False, "error_kind": "memory", "error": _policy_tb()})
        return
    except BaseException:
        emit({"ok": False, "error_kind": "crash", "error": _policy_tb()})
        return

    try:
        result = driver(policy, job.get("args", {}))
        emit({"ok": True, "result": result})
    except ImportError as e:
        emit({"ok": False, "error_kind": "import", "error": str(e)})
    except MemoryError:  # Linux: RLIMIT_AS turns an allocation over the cap into MemoryError
        emit({"ok": False, "error_kind": "memory", "error": _policy_tb()})
    except BaseException:
        emit({"ok": False, "error_kind": "crash", "error": _policy_tb()})


def _policy_tb() -> str:
    """Traceback limited to policy frames where possible, so feedback is readable."""
    exc_type, exc, tb = sys.exc_info()
    frames = [f for f in traceback.extract_tb(tb) if f.filename == "<policy>"]
    lines = traceback.format_list(frames[-5:]) if frames else []
    return "".join(lines) + f"{exc_type.__name__}: {exc}"


if __name__ == "__main__":
    main()
