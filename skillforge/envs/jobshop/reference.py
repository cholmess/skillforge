"""Per-scenario reference values: EDD (zero point) and WT_ref (best known with hindsight).

WT_ref = min(best dispatching rule, CP-SAT sequence), where both are measured in the exact
simulator:
  1. every rule in rules.RULES is simulated on the realized scenario;
  2. CP-SAT solves the realized scenario with full hindsight (realized times, breakdown windows
     as fixed blocked intervals, sequence-dependent setups via AddCircuit, hinted with the best
     rule's sequence); its per-machine job ORDER is then replayed in the simulator as a fixed
     sequence policy. The CP-SAT model is an approximation (an operation may not straddle a
     breakdown; a setup may overlap one), so its own objective is recorded but never used.

So WT_ref is always an achievable value under the real semantics; it is "best known", not
proven optimal (Phase 0). CP-SAT runs single-threaded with a fixed seed and a deterministic
time limit, and results are cached per (instance, scenario, limit), so references are
reproducible.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

from skillforge import REPO_ROOT
from skillforge.envs.jobshop import sim
from skillforge.envs.jobshop.rules import RULES

CACHE_DIR = REPO_ROOT / "runs" / "cache" / "jobshop_ref"


def _key(params: dict[str, Any], scen_seed: int, limit: float) -> str:
    blob = json.dumps({"p": params, "s": scen_seed, "l": limit, "v": 2}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def sequence_policy(orders: list[list[int]]):
    """Dispatch each machine's jobs in a fixed order, idling until the next one can start."""
    pos = [0] * len(orders)

    def choose(st):
        m = st.machine
        if pos[m] < len(orders[m]) and orders[m][pos[m]] in st.candidates:
            pos[m] += 1
            return orders[m][pos[m] - 1]
        return None

    return choose


def orders_from_schedule(schedule: list[dict[str, Any]], n_machines: int) -> list[list[int]]:
    orders: list[list[int]] = [[] for _ in range(n_machines)]
    for e in sorted(schedule, key=lambda e: (e["start"], e["machine"])):
        orders[e["machine"]].append(e["job"])
    return orders


def solve_cpsat(params: dict[str, Any], scen: dict[str, Any], hint: list[dict[str, Any]],
                limit: float) -> dict[str, Any]:
    from ortools.sat.python import cp_model

    jobs, M, setup = params["jobs"], params["n_machines"], params["setup"]
    proc, downs = scen["proc"], scen["downs"]
    smax = max(max(max(r) for r in m) for m in setup)
    H = (max(j["release"] for j in jobs) + sum(sum(p) for p in proc)
         + sum(len(j["ops"]) for j in jobs) * smax + sum(b - a for d in downs for a, b in d) + 10)

    md = cp_model.CpModel()
    b, s, e, by_m = {}, {}, {}, {m: [] for m in range(M)}
    for j, jb in enumerate(jobs):
        for k, (m, _) in enumerate(jb["ops"]):
            b[j, k] = md.NewIntVar(jb["release"], H, f"b{j}_{k}")   # block start (setup begins)
            s[j, k] = md.NewIntVar(0, H, f"s{j}_{k}")                 # processing start
            e[j, k] = md.NewIntVar(0, H, f"e{j}_{k}")
            md.Add(s[j, k] >= b[j, k])
            iv = md.NewIntervalVar(s[j, k], proc[j][k], e[j, k], f"iv{j}_{k}")
            by_m[m].append((j, k, iv))
            if k > 0:
                md.Add(b[j, k] >= e[j, k - 1])
    for m in range(M):
        fixed = [md.NewIntervalVar(a, bb - a, bb, f"down{m}_{a}") for a, bb in downs[m] if a < H]
        md.AddNoOverlap([iv for _, _, iv in by_m[m]] + fixed)
        nodes = by_m[m]
        arcs = []
        for u, (ju, ku, _) in enumerate(nodes, 1):
            first = md.NewBoolVar(f"f{m}_{u}")
            last = md.NewBoolVar(f"l{m}_{u}")
            arcs += [(0, u, first), (u, 0, last)]
            md.Add(s[ju, ku] >= b[ju, ku]).OnlyEnforceIf(first)
            for v, (jv, kv, _) in enumerate(nodes, 1):
                if u == v:
                    continue
                lit = md.NewBoolVar(f"a{m}_{u}_{v}")
                arcs.append((u, v, lit))
                st = setup[m][jobs[ju]["family"]][jobs[jv]["family"]]
                md.Add(b[jv, kv] >= e[ju, ku]).OnlyEnforceIf(lit)
                md.Add(s[jv, kv] >= b[jv, kv] + st).OnlyEnforceIf(lit)
        if nodes:
            md.AddCircuit(arcs)
    tard = []
    for j, jb in enumerate(jobs):
        T = md.NewIntVar(0, H, f"T{j}")
        md.Add(T >= e[j, len(jb["ops"]) - 1] - jb["due"])
        tard.append(jb["weight"] * T)
    md.Minimize(sum(tard))
    for ev in hint:  # best rule's block starts (may be infeasible under the model; only a hint)
        md.AddHint(b[ev["job"], ev["op"]], ev["start"])

    solver = cp_model.CpSolver()
    p = solver.parameters
    p.num_workers = 1
    p.random_seed = 0
    p.max_deterministic_time = float(limit)
    p.max_time_in_seconds = float(limit) * 4  # safety net; the deterministic limit normally binds
    status = solver.Solve(md)
    name = solver.StatusName(status)
    out: dict[str, Any] = {"status": name}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        out["objective"] = int(solver.ObjectiveValue())
        out["bound"] = int(solver.BestObjectiveBound())
        orders = [[j for j, k, _ in sorted(by_m[m], key=lambda t: solver.Value(s[t[0], t[1]]))] for m in range(M)]
        out["orders"] = orders
    return out


_KEY_LOCKS: dict[str, threading.Lock] = {}
_KEY_LOCKS_GUARD = threading.Lock()


def reference(params: dict[str, Any], scen_seed: int, limit: float, cache_dir: Path | None = None) -> dict[str, Any]:
    cache_dir = Path(cache_dir) if cache_dir else CACHE_DIR
    key = _key(params, scen_seed, limit)
    f = cache_dir / f"{key}.json"
    if f.exists():
        return json.loads(f.read_text())
    # Arms evaluate the same scenario concurrently (worker threads): one solve per key.
    with _KEY_LOCKS_GUARD:
        lock = _KEY_LOCKS.setdefault(key, threading.Lock())
    with lock:
        if f.exists():
            return json.loads(f.read_text())
        out = _compute(params, scen_seed, limit)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f"{key}.{os.getpid()}.{threading.get_ident()}.tmp")  # unique per writer
        tmp.write_text(json.dumps(out))
        tmp.replace(f)  # atomic rename; other processes may race, last identical write wins
        return out


def _compute(params: dict[str, Any], scen_seed: int, limit: float) -> dict[str, Any]:
    from skillforge.envs.jobshop.generator import realize

    scen = realize(params, scen_seed)
    prob = sim.problem_from_params(params)
    rules = {}
    best = None
    for name, R in RULES.items():
        r = sim.run(params, scen, R(prob).choose)
        rules[name] = r.weighted_tardiness
        if best is None or r.weighted_tardiness < best.weighted_tardiness:
            best = r
    cp = solve_cpsat(params, scen, best.schedule, limit)
    if "orders" in cp:
        cp["simulated_wt"] = sim.run(params, scen, sequence_policy(cp["orders"])).weighted_tardiness
    candidates = list(rules.values()) + ([cp["simulated_wt"]] if "simulated_wt" in cp else [])
    out = {
        "wt_edd": rules["EDD"],
        "wt_ref": min(candidates),
        "ref_source": "cpsat" if cp.get("simulated_wt") is not None and cp["simulated_wt"] <= min(rules.values()) else
                      min(rules, key=rules.get),
        "rules": rules,
        "cpsat": {k: v for k, v in cp.items() if k != "orders"},
    }
    return out


def score(wt_policy: int, ref: dict[str, Any], eps: float = 1.0) -> float:
    denom = max(ref["wt_edd"] - ref["wt_ref"], eps)
    return float(min(1.0, max(0.0, 1.0 - (wt_policy - ref["wt_ref"]) / denom)))
