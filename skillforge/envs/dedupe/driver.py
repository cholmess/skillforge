"""Sandbox drivers for customer dedup. Run inside the sandbox child; the parent validates the
output and scores it against the truth, which never enters the sandbox."""

from __future__ import annotations

from typing import Any

from skillforge.envs.dedupe.api import Record


def run_resolve(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    records = tuple(Record(**r) for r in args["records"])
    out = policy_module.Policy().resolve(records)
    try:
        clusters = {str(k): str(v) for k, v in out["clusters"].items()}
        flags = [[str(a), str(b)] for a, b in out.get("flags", [])]
    except Exception as e:  # noqa: BLE001 - malformed output is reported, not raised
        return {"invalid": f"resolve() must return {{'clusters': dict, 'flags': list of pairs}}: {e!r}"}
    return {"invalid": None, "clusters": clusters, "flags": flags}


def run_validators(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    """A skill's validators.py `check(Policy, records) -> list[str]` on the policy."""
    import traceback

    from skillforge.sandbox.child import load_restricted

    try:
        mod = load_restricted(args["validators"], "__validators__", "<validators>",
                              args["allowed_imports"], args["extra_allowed_modules"])
        msgs = mod.check(policy_module.Policy, tuple(Record(**r) for r in args["records"]))
    except BaseException as e:  # noqa: BLE001 - reported as feedback
        frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename in ("<validators>", "<policy>")]
        return {"error": "".join(traceback.format_list(frames[-4:])) + f"{type(e).__name__}: {e}"}
    if not isinstance(msgs, (list, tuple)):
        return {"error": f"check() must return a list of strings, got {type(msgs).__name__}"}
    return {"messages": [str(m)[:500] for m in list(msgs)[:20]]}
