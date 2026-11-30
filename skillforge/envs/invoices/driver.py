"""Sandbox drivers for invoices. Run inside the sandbox child.

The child only ever receives the invoice TEXTS, never the ground truth, and returns the raw
predictions (made JSON-safe and size-capped). Scoring happens in the parent.
"""

from __future__ import annotations

import traceback
from decimal import Decimal
from typing import Any

from skillforge.envs.invoices.api import Batch

MAX_STR = 400
MAX_LIST = 60
MAX_DEPTH = 4
MAX_ERRORS = 3


def jsonable(x: Any, depth: int = 0) -> Any:
    """A JSON-safe, size-capped copy of a prediction (Decimal -> str, unknown types -> None)."""
    if depth > MAX_DEPTH:
        return None
    if x is None or isinstance(x, bool):
        return x
    if isinstance(x, (int, float)):
        return x if x == x and x not in (float("inf"), float("-inf")) else None
    if isinstance(x, Decimal):
        return str(x) if x.is_finite() else None
    if isinstance(x, str):
        return x[:MAX_STR]
    if isinstance(x, dict):
        return {str(k)[:40]: jsonable(v, depth + 1) for k, v in list(x.items())[:20] if isinstance(k, str)}
    if isinstance(x, (list, tuple)):
        return [jsonable(v, depth + 1) for v in list(x)[:MAX_LIST]]
    return None


def _policy_frames(e: BaseException) -> str:
    frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == "<policy>"]
    return "".join(traceback.format_list(frames[-3:])) + f"{type(e).__name__}: {str(e)[:300]}"


def _construct(cls, batch: Batch):
    """Policy(batch) as documented; a Policy() without arguments is tolerated."""
    try:
        return cls(batch)
    except TypeError as first:
        try:
            return cls()
        except TypeError:
            raise first from None


def run_batch(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    batch = Batch(n_invoices=len(args["texts"]))
    try:
        policy = _construct(policy_module.Policy, batch)
    except Exception as e:  # noqa: BLE001 - reported to the solver
        return {"invalid": "Policy(batch) failed:\n" + _policy_frames(e), "predictions": []}
    preds, errors, n_failed = [], [], 0
    for i, text in enumerate(args["texts"]):
        try:
            out = policy.extract(text)
        except Exception as e:  # noqa: BLE001 - one bad invoice costs that invoice only
            n_failed += 1
            if len(errors) < MAX_ERRORS:
                errors.append(f"invoice {i}: " + _policy_frames(e))
            preds.append(None)
            continue
        if not isinstance(out, dict):
            n_failed += 1
            if len(errors) < MAX_ERRORS:
                errors.append(f"invoice {i}: extract() returned {type(out).__name__}, expected dict")
            preds.append(None)
            continue
        preds.append(jsonable(out))
    return {"invalid": None, "predictions": preds, "errors": errors, "n_failed": n_failed}


def run_validators(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    """A skill's validators.py `check(Policy, batch) -> list[str]` on the policy (batch.samples set)."""
    from skillforge.sandbox.child import load_restricted

    try:
        mod = load_restricted(args["validators"], "__validators__", "<validators>",
                              args["allowed_imports"], args["extra_allowed_modules"])
        msgs = mod.check(policy_module.Policy, Batch(n_invoices=len(args["texts"]), samples=tuple(args["texts"])))
    except BaseException as e:  # noqa: BLE001 - reported as feedback
        frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename in ("<validators>", "<policy>")]
        return {"error": "".join(traceback.format_list(frames[-4:])) + f"{type(e).__name__}: {e}"}
    if not isinstance(msgs, (list, tuple)):
        return {"error": f"check() must return a list of strings, got {type(msgs).__name__}"}
    return {"messages": [str(m)[:500] for m in list(msgs)[:20]]}
