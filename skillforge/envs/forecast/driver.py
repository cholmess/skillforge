"""Sandbox drivers for demand forecasting. Output is validated again by the parent."""

from __future__ import annotations

from typing import Any

import numpy as np

from skillforge.envs.forecast import generator
from skillforge.envs.forecast.api import Problem


def problem_from_params(params: dict[str, Any]) -> Problem:
    real = generator.realize(params)
    T = params["history_days"]
    return Problem(
        n_products=params["n_products"], n_stores=params["n_stores"], history_days=T,
        horizon=params["horizon"], sales=real["sales"], price=real["price"], promo=real["promo"],
        is_open=real["is_open"], restock_qty=real["restock_qty"], category=real["category"],
        dow=real["dow"], doy=real["doy"],
    )


def run_forecast(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    params = args["params"]
    policy = policy_module.Policy(problem_from_params(params))
    fc = np.asarray(policy.forecast(), dtype=float)
    declared = getattr(policy, "validation_wape", None)
    try:
        declared = None if declared is None else float(declared)
    except (TypeError, ValueError):
        declared = None
    return {"forecast": fc.tolist(), "declared_wape": declared}


def run_validators(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    """A skill's validators.py `check(Policy, problem) -> list[str]` on the policy."""
    import traceback

    from skillforge.sandbox.child import load_restricted

    try:
        mod = load_restricted(args["validators"], "__validators__", "<validators>",
                              args["allowed_imports"], args["extra_allowed_modules"])
        msgs = mod.check(policy_module.Policy, problem_from_params(args["params"]))
    except BaseException as e:  # noqa: BLE001 - reported as feedback
        frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename in ("<validators>", "<policy>")]
        return {"error": "".join(traceback.format_list(frames[-4:])) + f"{type(e).__name__}: {e}"}
    if not isinstance(msgs, (list, tuple)):
        return {"error": f"check() must return a list of strings, got {type(msgs).__name__}"}
    return {"messages": [str(m)[:500] for m in list(msgs)[:20]]}
