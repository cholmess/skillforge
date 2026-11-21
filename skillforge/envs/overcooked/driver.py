"""Sandbox driver: runs the policy for every episode seed and records its actions.

Executed inside the sandbox child. Its output is NOT trusted for scoring: the parent replays
the recorded actions (env.py). Soup counts reported here are only used to detect divergence.
"""

from __future__ import annotations

import os
from typing import Any

from skillforge.envs.overcooked import sim


def run_episodes(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    sim.set_planner_cache_dir(os.getcwd())  # the child's private temp dir
    grid = tuple(args["grid"])
    horizon = int(args["horizon"])
    layout = sim.make_layout(grid)
    episodes = []
    for seed in args["seeds"]:
        policy = policy_module.Policy(layout)
        try:
            res = sim.run_episode(grid, horizon, int(seed), lambda view, t: policy.action(view, sim.POLICY_INDEX))
        except sim.InvalidAction as e:
            return {"invalid": str(e), "seed": seed, "episodes": episodes}
        episodes.append({"seed": seed, "actions": res.actions, "soups": res.soups})
    return {"invalid": None, "episodes": episodes}


def run_validators(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    """Run a skill's validators.py `check(Policy, layout) -> list[str]` against the policy.

    The validators source is untrusted (model-written) and is loaded with the same restricted
    builtins as the policy. Errors are reported as text, never raised.
    """
    import traceback

    from skillforge.envs.overcooked import api
    from skillforge.sandbox.child import load_restricted

    try:
        mod = load_restricted(args["validators"], "__validators__", "<validators>",
                              args["allowed_imports"], args["extra_allowed_modules"])
        msgs = mod.check(policy_module.Policy, api.layout_from_grid(args["grid"]))
    except BaseException as e:  # noqa: BLE001 - report everything as feedback
        frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename in ("<validators>", "<policy>")]
        return {"error": "".join(traceback.format_list(frames[-4:])) + f"{type(e).__name__}: {e}"}
    if not isinstance(msgs, (list, tuple)):
        return {"error": f"check() must return a list of strings, got {type(msgs).__name__}"}
    return {"messages": [str(m)[:500] for m in list(msgs)[:20]]}
