"""Scoring against the ground truth (score 1) and the regex baseline (score 0).

Never shown to the arms, the teacher or the mentor.

Per batch:
- field F1 over every field of every document: vendor, number, date, currency, subtotal, taxes,
  total, and the five fields of every line item. Text compares ignoring case and repeated
  whitespace; amounts compare exactly to the cent. Predicted line items are matched one-to-one
  to the true ones (greedy, most agreeing fields first); unmatched lines count as errors.
- flag F1 over the batch (1 when there are no true flags and none predicted).
- quality = 0.8 * field F1 + 0.2 * flag F1.
- score = (quality - baseline quality) / max(1 - baseline quality, 0.05), clipped to [0, 1],
  where the baseline is baseline.Policy (a simple regex extractor) on the same texts.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from skillforge.envs.invoices.api import FLAGS, LINE_FIELDS

TEXT_FIELDS = ("vendor", "number", "date", "currency")
AMOUNT_FIELDS = ("subtotal", "taxes", "total")
LINE_AMOUNTS = ("quantity", "unit_price", "tax_rate", "line_total")
FIELD_WEIGHT, FLAG_WEIGHT = 0.8, 0.2
MAX_LINES = 60
MIN_GAP = 0.05


def norm_text(x: Any) -> str | None:
    if not isinstance(x, str):
        return None
    s = " ".join(x.split()).casefold()
    return s or None


def parse_amount(x: Any) -> Decimal | None:
    if isinstance(x, bool) or x is None:
        return None
    if isinstance(x, (int, float, Decimal)):
        s = str(x)
    elif isinstance(x, str):
        s = x.strip().replace(" ", "")
    else:
        return None
    try:
        d = Decimal(s)
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite():
        return None
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _present(x: Any) -> bool:
    return x is not None and not (isinstance(x, str) and not x.strip())


def _eq(field: str, pred: Any, true: Any) -> bool:
    if field in AMOUNT_FIELDS or field in LINE_AMOUNTS:
        p = parse_amount(pred)
        return p is not None and p == parse_amount(true)
    return norm_text(pred) is not None and norm_text(pred) == norm_text(true)


def _line_agreement(p: dict[str, Any], t: dict[str, Any]) -> int:
    return sum(_eq(f, p.get(f), t[f]) for f in LINE_FIELDS)


def score_document(pred: Any, true: dict[str, Any]) -> dict[str, Any]:
    """Counts for one document: tp / n_pred / n_true over fields, and the flag sets."""
    true_lines = true["lines"]
    n_true = len(TEXT_FIELDS) + len(AMOUNT_FIELDS) + len(LINE_FIELDS) * len(true_lines)
    out = {"tp": 0, "n_pred": 0, "n_true": n_true, "flags_pred": [], "flags_true": list(true["flags"]),
           "fields_ok": {}}
    if not isinstance(pred, dict):
        return out
    for f in TEXT_FIELDS + AMOUNT_FIELDS:
        v = pred.get(f)
        if _present(v):
            out["n_pred"] += 1
            ok = _eq(f, v, true[f])
            out["tp"] += ok
            out["fields_ok"][f] = ok
        else:
            out["fields_ok"][f] = False

    plines = pred.get("lines")
    plines = [l for l in plines[:MAX_LINES] if isinstance(l, dict)] if isinstance(plines, list) else []
    out["n_pred"] += sum(_present(l.get(f)) for l in plines for f in LINE_FIELDS)
    pairs = sorted(((_line_agreement(p, t), i, j) for i, p in enumerate(plines) for j, t in enumerate(true_lines)),
                   key=lambda x: (-x[0], abs(x[1] - x[2]), x[1], x[2]))
    used_p, used_t, line_tp = set(), set(), 0
    for agree, i, j in pairs:
        if agree == 0 or i in used_p or j in used_t:
            continue
        used_p.add(i)
        used_t.add(j)
        line_tp += agree
    out["tp"] += line_tp
    out["fields_ok"]["lines"] = (line_tp == len(LINE_FIELDS) * len(true_lines) == len(LINE_FIELDS) * len(plines))

    flags = pred.get("flags")
    if isinstance(flags, (list, tuple)):
        out["flags_pred"] = sorted({f for f in flags if isinstance(f, str) and f in FLAGS})
    return out


def f1(tp: float, n_pred: float, n_true: float) -> float:
    return 1.0 if n_pred + n_true == 0 else 2 * tp / (n_pred + n_true)


def batch_quality(preds: list[Any], truths: list[dict[str, Any]]) -> dict[str, Any]:
    docs = [score_document(p, t) for p, t in zip(preds, truths)]
    tp = sum(d["tp"] for d in docs)
    n_pred = sum(d["n_pred"] for d in docs)
    n_true = sum(d["n_true"] for d in docs)
    ftp = sum(len(set(d["flags_pred"]) & set(d["flags_true"])) for d in docs)
    fpred = sum(len(d["flags_pred"]) for d in docs)
    ftrue = sum(len(d["flags_true"]) for d in docs)
    field_f1, flag_f1 = f1(tp, n_pred, n_true), f1(ftp, fpred, ftrue)
    keys = TEXT_FIELDS + AMOUNT_FIELDS + ("lines",)
    acc = {k: round(sum(d["fields_ok"].get(k, False) for d in docs) / max(len(docs), 1), 4) for k in keys}
    return {
        "quality": FIELD_WEIGHT * field_f1 + FLAG_WEIGHT * flag_f1,
        "field_f1": field_f1, "flag_f1": flag_f1,
        "flag_precision": (ftp / fpred) if fpred else None, "flag_recall": (ftp / ftrue) if ftrue else None,
        "field_accuracy": acc,
    }


def score(quality: float, baseline_quality: float) -> float:
    s = (quality - baseline_quality) / max(1.0 - baseline_quality, MIN_GAP)
    return float(min(1.0, max(0.0, s)))


def baseline_predictions(texts: list[str]) -> list[Any]:
    """The regex baseline, run in the parent (trusted code, no sandbox needed)."""
    from skillforge.envs.invoices.baseline import Policy

    pol = Policy()
    out = []
    for t in texts:
        try:
            out.append(pol.extract(t))
        except Exception:  # noqa: BLE001 - the baseline is allowed to miss
            out.append(None)
    return out
