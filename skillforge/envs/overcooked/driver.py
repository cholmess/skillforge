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
