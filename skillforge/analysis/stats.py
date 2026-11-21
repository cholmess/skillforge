"""Paired bootstrap statistics over test instances.

Unit of analysis = test instance. Each arm's score on an instance is the mean over its
repeats (infrastructure errors excluded; invalid results count as 0). One set of bootstrap
resamples of the instance indices is shared by every arm and contrast, so contrasts are paired.
"""

from __future__ import annotations

from typing import Any

import numpy as np

N_BOOT = 10_000
SEED = 20261121  # fixed: the CIs are reproducible


def instance_means(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """{label: {instance_id: mean score over repeats}}; infra errors excluded."""
    acc: dict[str, dict[str, list[float]]] = {}
    for r in rows:
        if r.get("infra_error") or r.get("score") is None:
            continue
        acc.setdefault(r["label"], {}).setdefault(r["instance_id"], []).append(float(r["score"]))
    return {lab: {i: float(np.mean(v)) for i, v in d.items()} for lab, d in acc.items()}


class Bootstrap:
    def __init__(self, means: dict[str, dict[str, float]], n_boot: int = N_BOOT, seed: int = SEED):
        common = set.intersection(*(set(d) for d in means.values())) if means else set()
        self.instances = sorted(common)
        self.dropped = {lab: sorted(set(d) - common) for lab, d in means.items() if set(d) - common}
        self.X = {lab: np.array([d[i] for i in self.instances]) for lab, d in means.items()}
        n = len(self.instances)
        rng = np.random.default_rng(seed)
        self.idx = rng.integers(0, n, size=(n_boot, n)) if n else np.zeros((0, 0), dtype=int)

    def mean_ci(self, label: str) -> dict[str, Any]:
        x = self.X[label]
        if not len(x):
            return {"mean": None, "ci": [None, None], "n_instances": 0}
        boots = x[self.idx].mean(axis=1)
        return {"mean": float(x.mean()), "ci": _pct(boots), "n_instances": int(len(x))}

    def contrast(self, a: str, b: str) -> dict[str, Any]:
        d = self.X[a] - self.X[b]
        if not len(d):
            return {"diff": None, "ci": [None, None], "excludes_zero": False, "verdict": "no data"}
        boots = d[self.idx].mean(axis=1)
        lo, hi = _pct(boots)
        excl = lo > 0 or hi < 0
        if lo > 0:
            verdict = f"{a} scores higher than {b} (95% CI excludes 0)"
        elif hi < 0:
            verdict = f"{a} scores lower than {b} (95% CI excludes 0)"
        else:
            verdict = f"no detectable difference between {a} and {b} (95% CI includes 0)"
        return {"a": a, "b": b, "diff": float(d.mean()), "ci": [lo, hi], "excludes_zero": excl, "verdict": verdict}


def _pct(x: np.ndarray) -> list[float]:
    lo, hi = np.percentile(x, [2.5, 97.5])
    return [float(lo), float(hi)]
