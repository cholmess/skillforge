"""Sandbox drivers for job-shop. Run inside the sandbox child; output is not trusted for
scoring (the parent replays the recorded decisions)."""

from __future__ import annotations

from typing import Any

from skillforge.envs.jobshop import generator, sim


def run_scenarios(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    params = args["params"]
    problem = sim.problem_from_params(params)
    out = []
    for seed in args["seeds"]:
        scen = generator.realize(params, int(seed))
        policy = policy_module.Policy(problem)
        try:
            res = sim.run(params, scen, policy.choose)
        except sim.InvalidDecision as e:
            return {"invalid": str(e), "seed": seed, "scenarios": out}
        out.append({"seed": seed, "decisions": res.decisions, "weighted_tardiness": res.weighted_tardiness})
    return {"invalid": None, "scenarios": out}


def run_validators(policy_module, args: dict[str, Any]) -> dict[str, Any]:
    """A skill's validators.py `check(Policy, problem) -> list[str]` on the policy."""
    import traceback

    from skillforge.sandbox.child import load_restricted

    try:
        mod = load_restricted(args["validators"], "__validators__", "<validators>",
                              args["allowed_imports"], args["extra_allowed_modules"])
        msgs = mod.check(policy_module.Policy, sim.problem_from_params(args["params"]))
    except BaseException as e:  # noqa: BLE001 - reported as feedback
        frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename in ("<validators>", "<policy>")]
        return {"error": "".join(traceback.format_list(frames[-4:])) + f"{type(e).__name__}: {e}"}
    if not isinstance(msgs, (list, tuple)):
        return {"error": f"check() must return a list of strings, got {type(msgs).__name__}"}
    return {"messages": [str(m)[:500] for m in list(msgs)[:20]]}
