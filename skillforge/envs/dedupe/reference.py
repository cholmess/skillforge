"""Scoring for customer dedup. The reference (score 1) is the ground truth, known by construction.

S = 0.8 * B-cubed F1 (clusters) + 0.2 * F1 (flags)
score = (S - S_naive) / max(1 - S_naive, EPS), clipped to [0, 1]

S_naive is the baseline that merges only records with the same lowercased email (records with
no email stay alone) and flags nothing.

Flags: a predicted pair is correct when it joins an ambiguous record with a record of the
customer it looks like. Precision = correct pairs / flagged pairs; recall = ambiguous records
with at least one correct pair / ambiguous records.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

W_CLUSTERS, W_FLAGS = 0.8, 0.2
EPS = 1e-9


def _f1(p: float, r: float) -> float:
    return 2 * p * r / (p + r) if p + r > 0 else 0.0


def bcubed(pred: dict[str, Any], truth: dict[str, Any]) -> tuple[float, float, float]:
    """B-cubed precision, recall and F1 of clusters. O(n) with pair counts."""
    both = Counter((pred[i], truth[i]) for i in truth)
    psize = Counter(pred[i] for i in truth)
    tsize = Counter(truth.values())
    n = len(truth)
    p = sum(c * c / psize[pc] for (pc, _), c in both.items()) / n
    r = sum(c * c / tsize[tc] for (_, tc), c in both.items()) / n
    return p, r, _f1(p, r)


def flag_scores(flags: list[list[str]], ambiguous: list[list[Any]]) -> tuple[float, float, float]:
    if not ambiguous:
        return (1.0, 1.0, 1.0) if not flags else (0.0, 1.0, 0.0)
    anchor = {y: set(group) for y, group in ambiguous}
    hit, correct = set(), 0
    for a, b in flags:
        for y, x in ((a, b), (b, a)):
            if x in anchor.get(y, ()):
                hit.add(y)
                correct += 1
                break
    p = correct / len(flags) if flags else 0.0
    r = len(hit) / len(anchor)
    return p, r, _f1(p, r)


def naive_clusters(records: list[dict[str, str]]) -> dict[str, str]:
    return {r["id"]: ("e:" + r["email"].strip().lower()) if r["email"].strip() else "id:" + r["id"]
            for r in records}


def combined(clusters: dict[str, Any], flags: list[list[str]], params: dict[str, Any]) -> dict[str, float]:
    b3 = bcubed(clusters, params["truth"])
    fl = flag_scores(flags, params["ambiguous"])
    return {"b3_precision": b3[0], "b3_recall": b3[1], "b3_f1": b3[2],
            "flag_precision": fl[0], "flag_recall": fl[1], "flag_f1": fl[2],
            "S": W_CLUSTERS * b3[2] + W_FLAGS * fl[2]}


def naive_S(params: dict[str, Any]) -> float:
    return combined(naive_clusters(params["records"]), [], params)["S"]


def score(S: float, S_naive: float) -> float:
    return min(1.0, max(0.0, (S - S_naive) / max(1.0 - S_naive, EPS)))


def household_merges(clusters: dict[str, Any], params: dict[str, Any]) -> int:
    """Trap 1 metric: household member pairs (different people) put in the same cluster."""
    return sum(clusters[a] == clusters[b] for a, b in params["household_pairs"])


def trap_errors(clusters: dict[str, Any], params: dict[str, Any]) -> dict[str, int]:
    """Traps 5 to 8 metric: per trap, pairs that had to be merged or split and were not."""
    return {name: sum(clusters[a] != clusters[b] for a, b in t["merge"])
            + sum(clusters[a] == clusters[b] for a, b in t["split"])
            for name, t in params["trap_pairs"].items()}
