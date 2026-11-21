"""Generic trusted drivers. Env-specific drivers live with each env."""

from __future__ import annotations

from typing import Any


def call(policy, args: dict[str, Any]) -> Any:
    """Instantiate Policy() and call one method: args = {"method", "args": [...]}."""
    obj = policy.Policy()
    return getattr(obj, args["method"])(*args.get("args", []))


def probe_network(policy, args: dict[str, Any]) -> Any:
    """Trusted code that tries the network. Used to test the OS-level block."""
    import socket

    try:
        socket.create_connection((args.get("host", "1.1.1.1"), args.get("port", 443)), timeout=3)
        return "connected"
    except OSError as e:
        return f"blocked: {type(e).__name__}"


def probe_fork(policy, args: dict[str, Any]) -> Any:
    """Trusted code that tries to spawn a process. Used to test the fork block."""
    import subprocess

    try:
        subprocess.run(["/bin/echo", "hi"], capture_output=True, timeout=5)
        return "spawned"
    except OSError as e:
        return f"blocked: {type(e).__name__}"


def probe_env(policy, args: dict[str, Any]) -> Any:
    """Trusted code that lists the child's environment variable names."""
    import os

    return sorted(os.environ)


def probe_file(policy, args: dict[str, Any]) -> Any:
    """Trusted code that tries to read a path. Used to test the read-deny rules."""
    try:
        with open(args["path"]) as f:
            f.read(1)
        return "readable"
    except OSError as e:
        return f"blocked: {type(e).__name__}"
