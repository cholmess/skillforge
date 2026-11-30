"""Calibration ladder for the invoices correct_threshold (no API calls, no sandbox needed).

Scores policies of increasing skill on the real practice batches (seeds 1000-1009) and on 20
test-regime batches with throwaway seeds (never the frozen ones), using the env's own scoring.

    uv run python reports/invoices_calibration.py
"""

from __future__ import annotations

import statistics
from contextlib import contextmanager

from skillforge.envs.invoices import generator as gen, reference as ref, reference_policy as rp
from skillforge.envs.invoices.baseline import Policy as Baseline

PRACTICE_SEEDS = list(range(1000, 1010))          # = practice_seed_base + range(n_practice)
TEST_SEEDS = [gen.derive_seed("calibration", k) for k in range(20)]  # stand-ins for hidden seeds
THRESHOLDS = (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9)


class Full(rp.Policy):
    """The reference extractor."""


class NoFlags(rp.Policy):
    """Reads everything, never flags."""

    def extract(self, text):
        return {**super().extract(text), "flags": []}


class NoDupes(rp.Policy):
    """Checks arithmetic but forgets earlier invoices (no duplicate_number)."""

    def extract(self, text):
        self.seen = set()
        return super().extract(text)


class NaiveDates(rp.Policy):
    """Always reads numeric dates as day/month (ignores the US convention)."""

    def parse_date(self, s, country):
        return super().parse_date(s, "")


class NoOcrFix(rp.Policy):
    """Takes OCR'd digits at face value."""

    def extract(self, text):
        with no_ocr_fix():
            return super().extract(text)


class HeaderOnly(rp.Policy):
    """Header and totals right, no line items, no flags."""

    def extract(self, text):
        return {**super().extract(text), "lines": [], "flags": []}


class Mid(rp.Policy):
    """A plausible first attempt: no OCR repair, day/month dates, no flags."""

    def parse_date(self, s, country):
        return super().parse_date(s, "")

    def extract(self, text):
        with no_ocr_fix():
            return {**super().extract(text), "flags": []}


@contextmanager
def no_ocr_fix():
    orig = rp.fix_ocr
    rp.fix_ocr = lambda s: s
    try:
        yield
    finally:
        rp.fix_ocr = orig


LADDER = [("baseline (regex)", Baseline), ("header only", HeaderOnly), ("mid: no OCR fix, D/M dates, no flags", Mid),
          ("no OCR fix", NoOcrFix), ("no flags", NoFlags), ("D/M dates only", NaiveDates),
          ("no duplicate check", NoDupes), ("full reference", Full)]


def run(policy_cls, regime: str, seeds: list[int]) -> list[float]:
    scores = []
    for s in seeds:
        p = gen.generate(s, regime)
        texts = gen.realize(p, gen.derive_seed("eval", s))
        truths = [gen.truth(d) for d in p["docs"]]
        pol = policy_cls()
        preds = []
        for t in texts:
            try:
                preds.append(pol.extract(t))
            except Exception:  # noqa: BLE001
                preds.append(None)
        q = ref.batch_quality(preds, truths)["quality"]
        qb = ref.batch_quality(ref.baseline_predictions(texts), truths)["quality"]
        scores.append(ref.score(q, qb))
    return scores


def main() -> None:
    head = "| policy | regime | mean | min | " + " | ".join(f">= {t}" for t in THRESHOLDS) + " |"
    print(head)
    print("|" + "---|" * (4 + len(THRESHOLDS)))
    for name, cls in LADDER:
        for regime, seeds in (("practice", PRACTICE_SEEDS), ("test", TEST_SEEDS)):
            sc = run(cls, regime, seeds)
            frac = " | ".join(f"{sum(x >= t for x in sc) / len(sc):.0%}" for t in THRESHOLDS)
            print(f"| {name} | {regime} | {statistics.mean(sc):.3f} | {min(sc):.3f} | {frac} |")


if __name__ == "__main__":
    main()
