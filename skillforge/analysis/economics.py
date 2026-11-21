"""Cost accounting and break-even (preregistered in prereg.ANALYSIS_PLAN).

Costs come from runs/calls.jsonl, one record per API call. A record without a cost (a dry run
made before prices were filled in) is priced from its tokens with the config prices, per call,
so tiered pricing still applies per prompt. If any needed price is missing, costs are
reported as unavailable instead of guessed.

  marginal cost of a result  = cost of the calls of that solve (all turns, the arm's model)
  C0 (one-time)              = every call of the forge run: teacher, mentor, the C0/C1 practice
                               rounds, regression gates, token counting
  cost per correct           = total marginal cost of an arm / its number of correct results
                               (score >= correct_threshold; invalid results still cost)
  break-even                 = N* = ceil(C0 / (C_F - C_H)) correct results, with C_F = cost per
                               correct for D (Fable cold) and C_H = cost per correct for C1 at
                               its last snapshot. Using cost per CORRECT result builds the quality
                               requirement in: "no break-even" if C1 has no correct result, or if
                               C_H >= C_F.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from skillforge.config import Config
from skillforge.llm.pricing import compute_cost

TASK_COUNTS = (100, 1_000, 10_000)


def _price(cfg: Config, rec: dict[str, Any]) -> float | None:
    if rec.get("cost_usd") is not None:
        return float(rec["cost_usd"])
    price = cfg.pricing.get(rec["model"])
    if price is None:
        return None
    try:
        return compute_cost(price, input_tokens=rec["input_tokens"], output_tokens=rec["output_tokens"],
                            cache_creation_input_tokens=rec["cache_creation_input_tokens"],
                            cache_read_input_tokens=rec["cache_read_input_tokens"])
    except ValueError:
        return None


def read_ledger(path: Path, run_id: str) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            if r["run_id"] == run_id:
                out.append(r)
    return out


def solve_costs(cfg: Config, ledger: list[dict[str, Any]]) -> tuple[dict[tuple, float], bool]:
    """{(arm, snapshot, instance_id, repeat): cost} for solve calls, and whether all were priced."""
    out: dict[tuple, float] = {}
    complete = True
    for r in ledger:
        if r["role"] not in ("student", "competitor") or (r.get("extra") or {}).get("kind") == "count_tokens":
            continue
        ex = r.get("extra") or {}
        key = (r["arm"], ex.get("snapshot"), r["instance_id"], ex.get("repeat"))
        c = _price(cfg, r)
        if c is None:
            complete = False
            continue
        out[key] = out.get(key, 0.0) + c
    return out, complete


def one_time_cost(cfg: Config, ledger: list[dict[str, Any]]) -> dict[str, Any]:
    by_role: dict[str, float] = {}
    missing = 0
    for r in ledger:
        c = _price(cfg, r)
        if c is None:
            missing += 1
            continue
        key = r["role"] if r["role"] != "student" else f"student:{r['arm']}"
        by_role[key] = by_role.get(key, 0.0) + c
    return {"total": None if missing else sum(by_role.values()), "by_role": by_role,
            "unpriced_calls": missing, "n_calls": len(ledger)}


def arm_costs(rows: list[dict[str, Any]], costs: dict[tuple, float], complete: bool,
              threshold: float | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.get("infra_error"):
            continue
        a = out.setdefault(r["label"], {"n": 0, "correct": 0, "total": 0.0})
        a["n"] += 1
        if threshold is not None and r["score"] is not None and r["score"] >= threshold:
            a["correct"] += 1
        a["total"] += costs.get((r["arm"], r["snapshot"], r["instance_id"], r["repeat"]), 0.0)
    for a in out.values():
        a["correct_rate"] = (a["correct"] / a["n"] if a["n"] else None) if threshold is not None else None
        if not complete:
            a.update(total=None, per_task=None, per_correct=None)
            continue
        a["per_task"] = a["total"] / a["n"] if a["n"] else None
        a["per_correct"] = (a["total"] / a["correct"]) if a["correct"] else None
    return out


def break_even(c0: float | None, c_f: float | None, c_h: float | None) -> dict[str, Any]:
    base = {"C0": c0, "C_F": c_f, "C_H": c_h, "unit": "correct result"}
    if c0 is None:
        return {**base, "n_star": None, "status": "unavailable", "reason": "one-time cost unknown (prices missing)"}
    if c_h is None:
        return {**base, "n_star": None, "status": "no_break_even",
                "reason": "Haiku + skill produced no correct result (quality threshold not met)"}
    if c_f is None:
        return {**base, "n_star": None, "status": "undefined",
                "reason": "Fable produced no correct result, so there is no frontier cost to beat"}
    if c_h >= c_f:
        return {**base, "n_star": None, "status": "no_break_even",
                "reason": "Haiku + skill costs at least as much per correct result as Fable"}
    n_star = math.ceil(c0 / (c_f - c_h))
    at = [{"n": n, "fable_total": n * c_f, "skill_total": c0 + n * c_h, "skill_cheaper": c0 + n * c_h < n * c_f}
          for n in TASK_COUNTS]
    return {**base, "n_star": n_star, "status": "break_even", "reason": None, "at_tasks": at}
