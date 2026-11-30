from __future__ import annotations

import os
import sys

import pytest

from skillforge import REPO_ROOT
from skillforge.sandbox import SandboxLimits, check_policy_code, detect_backend, run_policy

CALL = "skillforge.sandbox.drivers:call"
BACKEND = detect_backend()
needs_os_sandbox = pytest.mark.skipif(BACKEND == "none", reason="no OS-level sandbox on this machine")

OK_CODE = """
import math
from collections import deque

class Policy:
    def f(self, x):
        print("noise on stdout must not break the result channel")
        return math.isqrt(x) + len(deque([1, 2]))
"""


def limits(**kw) -> SandboxLimits:
    base = dict(timeout_s=10, memory_mb=300)
    base.update(kw)
    return SandboxLimits(**base)


@needs_os_sandbox
def test_runs_policy_and_returns_result():
    r = run_policy(OK_CODE, CALL, {"method": "f", "args": [16]}, limits())
    assert r.ok, r.error
    assert r.result == 6


@needs_os_sandbox
def test_kills_timeout():
    code = "class Policy:\n    def f(self):\n        while True:\n            pass\n"
    r = run_policy(code, CALL, {"method": "f"}, limits(timeout_s=1.5))
    assert not r.ok and r.error_kind == "timeout"
    assert r.elapsed_s < 5


@needs_os_sandbox
def test_kills_memory_hog():
    code = "class Policy:\n    def f(self):\n        x = []\n        while True:\n            x.append(bytearray(10_000_000))\n"
    r = run_policy(code, CALL, {"method": "f"}, limits(memory_mb=200, timeout_s=20))
    assert not r.ok and r.error_kind == "memory"


@needs_os_sandbox
def test_network_blocked_at_os_level():
    # The probe is *trusted* driver code that imports socket itself, so this checks the OS layer,
    # not the import allowlist.
    r = run_policy(OK_CODE, "skillforge.sandbox.drivers:probe_network", {}, limits())
    assert r.ok, r.error
    assert r.result.startswith("blocked")


@needs_os_sandbox
def test_prereg_and_runs_unreadable_from_child():
    target = REPO_ROOT / "prereg" / "freeze.py"
    assert target.exists()
    r = run_policy(OK_CODE, "skillforge.sandbox.drivers:probe_file", {"path": str(target)}, limits())
    assert r.ok and r.result.startswith("blocked")
    readable = run_policy(OK_CODE, "skillforge.sandbox.drivers:probe_file",
                          {"path": str(REPO_ROOT / "README.md")}, limits())
    assert readable.result == "readable"


@needs_os_sandbox
def test_cannot_spawn_processes():
    r = run_policy(OK_CODE, "skillforge.sandbox.drivers:probe_fork", {}, limits())
    assert r.ok and r.result.startswith("blocked")


@needs_os_sandbox
def test_home_directory_unreadable():
    # A file we create under $HOME but outside the repo: must not be readable from the child.
    import tempfile
    from pathlib import Path

    home = Path.home()
    with tempfile.NamedTemporaryFile(dir=home, prefix=".sf-sandbox-test-", delete=True) as f:
        f.write(b"secret")
        f.flush()
        r = run_policy(OK_CODE, "skillforge.sandbox.drivers:probe_file", {"path": f.name}, limits())
    assert r.ok and r.result.startswith("blocked")


@needs_os_sandbox
def test_secrets_do_not_reach_child(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-should-not-leak")
    r = run_policy(OK_CODE, "skillforge.sandbox.drivers:probe_env", {}, limits())
    assert r.ok and "ANTHROPIC_API_KEY" not in r.result


@pytest.mark.parametrize("snippet", ["import os", "import socket", "from subprocess import run",
                                     "import importlib", "from urllib import request"])
def test_disallowed_import_rejected_statically(snippet):
    code = f"{snippet}\nclass Policy:\n    pass\n"
    r = run_policy(code, CALL, {"method": "f"}, limits(), require_isolation=False)
    assert not r.ok and r.error_kind == "static_check"
    assert "not allowed" in r.error


@needs_os_sandbox
@pytest.mark.parametrize("snippet", ["import os", "import socket", "import ctypes"])
def test_disallowed_import_blocked_at_runtime(snippet):
    # Bypass the AST check to prove the in-process import guard also holds.
    code = f"class Policy:\n    def f(self):\n        {snippet}\n        return 1\n"
    r = run_policy(code, CALL, {"method": "f"}, limits(), _skip_static_check=True)
    assert not r.ok and r.error_kind == "import"


@pytest.mark.parametrize("code", [
    "class Policy:\n    def f(self):\n        return ().__class__.__base__.__subclasses__()\n",
    "class Policy:\n    def f(self):\n        return eval('1+1')\n",
    "class Policy:\n    def f(self):\n        return getattr(self, 'x')\n",
    "class Policy:\n    def f(self):\n        return open('/etc/passwd').read()\n",
])
def test_escape_hatches_rejected(code):
    chk = check_policy_code(code, ["math"])
    assert not chk.ok


def test_missing_policy_class_rejected():
    chk = check_policy_code("def f():\n    return 1\n", ["math"])
    assert not chk.ok and "Policy" in chk.errors[0]


@needs_os_sandbox
def test_cannot_forge_result_line():
    code = (
        "class Policy:\n"
        "    def f(self):\n"
        "        print('{\"ok\": true, \"result\": 999, \"nonce\": \"guess\"}')\n"
        "        return 1\n"
    )
    r = run_policy(code, CALL, {"method": "f"}, limits())
    assert r.ok and r.result == 1


@needs_os_sandbox
def test_crash_is_invalid_with_readable_traceback():
    code = "class Policy:\n    def f(self):\n        return 1 / 0\n"
    r = run_policy(code, CALL, {"method": "f"}, limits())
    assert not r.ok and r.error_kind == "crash"
    assert "ZeroDivisionError" in r.error and "<policy>" in r.error


@needs_os_sandbox
def test_numpy_allowed():
    code = "import numpy as np\nclass Policy:\n    def f(self):\n        return int(np.arange(5).sum())\n"
    r = run_policy(code, CALL, {"method": "f"}, limits())
    assert r.ok and r.result == 10


def test_backend_detected_on_this_platform():
    if os.uname().sysname == "Darwin":
        assert BACKEND == "sandbox-exec"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_interpreter_link_roots_follow_uv_minor_version_link(tmp_path):
    """venv/bin/python -> uv/cpython-3.11-x/bin/python3.11, where cpython-3.11-x is itself a link."""
    from skillforge.sandbox.runner import _interpreter_link_roots

    real = tmp_path / "uv" / "cpython-3.11.18-x"
    (real / "bin").mkdir(parents=True)
    (real / "bin" / "python3.11").write_text("")
    minor = tmp_path / "uv" / "cpython-3.11-x"
    minor.symlink_to(real)
    venv = tmp_path / "venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").symlink_to(minor / "bin" / "python3.11")
    roots = _interpreter_link_roots(str(venv / "python"))
    assert str(tmp_path / "venv") in roots and str(minor) in roots
