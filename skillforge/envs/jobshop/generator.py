"""Instance generator and scenario realization for stochastic job-shop.

An instance is static and public: jobs (ordered operations with nominal times), releases, due
dates, weights, setup families, the sequence-dependent setup matrix, and the regime's noise
and breakdown parameters (used by the simulator, never shown to policies).

A scenario is one realization drawn from a scenario seed: realized processing times and
machine breakdown windows. Evaluation seeds produce the scenarios used for scoring; dev
seeds produce different ones.

Regimes: test instances come from a shifted regime (more and longer breakdowns, noisier
processing times, tighter due dates) to test whether a policy is robust rather than tuned.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any

REGIMES: dict[str, dict[str, Any]] = {
    "practice": {
        "n_jobs": (8, 10), "n_machines": 4, "ops_per_job": (3, 4), "proc": (4, 20),
        "n_families": 3, "setup": (2, 8), "weights": (1, 2, 4),
        "due_factor": (1.6, 3.0),   # due = release + factor * job's nominal work (+ queueing allowance)
        "release_frac": 0.3,        # releases spread over this fraction of the nominal load
        "noise_sigma": 0.15,        # realized = nominal * lognormal(0, sigma)
        "breakdown_rate": 0.004,    # breakdowns per machine per time unit
        "breakdown_dur": (5, 15),
    },
    "test": {
        "n_jobs": (8, 10), "n_machines": 4, "ops_per_job": (3, 4), "proc": (4, 20),
        "n_families": 3, "setup": (2, 8), "weights": (1, 2, 4),
        "due_factor": (1.1, 2.2),
        "release_frac": 0.3,
        "noise_sigma": 0.25,
        "breakdown_rate": 0.01,
        "breakdown_dur": (6, 20),
    },
}


def derive_seed(*parts: Any) -> int:
    h = hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16)


MIN_RULE_GAP = 20      # EDD must be beaten by >= this much weighted tardiness by the best rule
MAX_ATTEMPTS = 50


def generate(seed: int, regime: str) -> dict[str, Any]:
    """Deterministic: same seed and regime -> same instance.

    Validation (like the Overcooked validator, this selects instances; disclose it): on two check
    scenarios derived from the generation seed (never from an evaluation seed), the best
    dispatching rule must beat EDD by >= MIN_RULE_GAP. That rules out instances where EDD is
    already near-perfect, which would make the score all-or-nothing.
    """
    from skillforge.envs.jobshop import sim
    from skillforge.envs.jobshop.rules import RULES

    for attempt in range(MAX_ATTEMPTS):
        params = _draw(derive_seed("jobshop-gen", regime, seed, attempt), regime)
        prob = sim.problem_from_params(params)
        ok = True
        for c in range(2):
            scen = realize(params, derive_seed("jobshop-check", regime, seed, attempt, c))
            wts = {n: sim.run(params, scen, R(prob).choose).weighted_tardiness for n, R in RULES.items()}
            if wts["EDD"] - min(wts.values()) < MIN_RULE_GAP:
                ok = False
                break
        if ok:
            params["gen_attempt"] = attempt
            return params
    raise RuntimeError(f"no valid {regime} instance for seed {seed} in {MAX_ATTEMPTS} attempts")


def _draw(gen_seed: int, regime: str) -> dict[str, Any]:
    R = REGIMES[regime]
    rng = random.Random(gen_seed)
    M, F = R["n_machines"], R["n_families"]
    n = rng.randint(*R["n_jobs"])
    jobs = []
    for j in range(n):
        k = rng.randint(*R["ops_per_job"])
        machines = rng.sample(range(M), k)
        ops = [[m, rng.randint(*R["proc"])] for m in machines]
        jobs.append({"id": j, "family": rng.randrange(F), "weight": rng.choice(R["weights"]), "ops": ops})
    load = sum(p for jb in jobs for _, p in jb["ops"]) / M
    for jb in jobs:
        jb["release"] = rng.randint(0, int(R["release_frac"] * load))
        work = sum(p for _, p in jb["ops"])
        # Allowance for queueing behind other jobs grows with the shop's load.
        jb["due"] = jb["release"] + round(rng.uniform(*R["due_factor"]) * work + 0.25 * load)
    setup = [[[0 if g == f else rng.randint(*R["setup"]) for f in range(F)] for g in range(F)] for _ in range(M)]
    return {
        "regime": regime, "n_machines": M, "n_families": F, "jobs": jobs, "setup": setup,
        "noise_sigma": R["noise_sigma"], "breakdown_rate": R["breakdown_rate"],
        "breakdown_dur": list(R["breakdown_dur"]),
    }


def horizon(params: dict[str, Any]) -> int:
    """Upper bound on any sensible schedule's length (breakdowns are drawn up to here)."""
    work = sum(p for jb in params["jobs"] for _, p in jb["ops"])
    smax = max((max(max(r) for r in m) for m in params["setup"]), default=0)
    n_ops = sum(len(jb["ops"]) for jb in params["jobs"])
    return int(max(jb["release"] for jb in params["jobs"]) + 3 * work + n_ops * smax + 200)


def realize(params: dict[str, Any], scenario_seed: int) -> dict[str, Any]:
    """Realized processing times proc[j][k] and breakdown windows downs[m] = [(start, end), ...]."""
    rng = random.Random(derive_seed("jobshop-scenario", scenario_seed))
    sigma = params["noise_sigma"]
    proc = [[max(1, round(p * rng.lognormvariate(0.0, sigma))) for _, p in jb["ops"]] for jb in params["jobs"]]
    H = horizon(params)
    downs = []
    lo, hi = params["breakdown_dur"]
    for _ in range(params["n_machines"]):
        t, wins = 0.0, []
        while True:
            t += rng.expovariate(params["breakdown_rate"])
            if t >= H:
                break
            a = int(t)
            b = a + rng.randint(lo, hi)
            if wins and a <= wins[-1][1]:  # overlapping windows merge
                wins[-1] = (wins[-1][0], max(wins[-1][1], b))
            else:
                wins.append((a, b))
            t = b
        downs.append(wins)
    return {"proc": proc, "downs": downs}
