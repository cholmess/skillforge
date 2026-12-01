import dataclasses
import numpy as np


def _run(Policy, pb):
    return np.asarray(Policy(pb).forecast(), dtype=float)


def check(Policy, layout):
    msgs = []
    try:
        pb = layout
        sales = np.asarray(pb.sales, dtype=float)
        P, S, T = sales.shape
        price = np.asarray(pb.price, dtype=float)
        H = price.shape[2] - T
        op = np.nan_to_num(np.asarray(pb.is_open, dtype=float)) > 0
        try:
            pol = Policy(pb)
            f = np.asarray(pol.forecast(), dtype=float)
        except Exception as e:
            return ["policy raised: %r (add a try/except fallback; do NOT submit this version, submit your last working code)" % (e,)]
        try:
            why = pol.fallback_reason
        except Exception:
            why = None
        if why:
            msgs.append("FALLBACK ACTIVE, main model crashed, score is the naive fallback (do not submit this version unless fixed and re-run): %s" % (str(why)[:300],))
        if f.shape != (P, S, H):
            return msgs + ["forecast shape %s, expected %s" % (f.shape, (P, S, H))]
        if not np.all(np.isfinite(f)):
            msgs.append("forecast has NaN/inf: finish with nan_to_num + maximum(0)")
            f = np.nan_to_num(f)
        if (f < 0).any():
            msgs.append("negative forecasts: clip at 0")
        opf = np.broadcast_to(op[None, :, T:], f.shape)
        if (~opf).any() and np.abs(f[~opf]).max() > 1e-9:
            msgs.append("non-zero forecast on days the store is closed in the future")
        if opf.any():
            spread = np.where(opf, f, -np.inf).max(axis=2) - np.where(opf, f, np.inf).min(axis=2)
            if spread.max() <= 1e-9:
                msgs.append("forecast is flat over the open days of every series: this looks like the fallback, not the model (did the main model raise inside try/except?)")
        oph = np.broadcast_to(op[None, :, T - 28:T], (P, S, 28))
        rec = sales[:, :, T - 28:]
        m = np.isfinite(rec) & oph
        if m.any() and opf.any():
            ratio = f[opf].mean() / max(np.nan_to_num(rec)[m].mean(), 1e-9)
            if ratio < 0.7:
                msgs.append("mean forecast is %.2fx recent sales: levels look biased low (zeros/NaN/stockouts in target?)" % ratio)
            if ratio > 3.0:
                msgs.append("mean forecast is %.2fx recent sales: possible blow-up (elasticity/trend/imputation)" % ratio)
        try:
            v = pol.validation_wape
            if v is None or not np.isfinite(float(v)) or float(v) < 0:
                msgs.append("validation_wape not set: evaluate on the last 28 days as holdout")
        except Exception:
            msgs.append("validation_wape not set: evaluate on the last 28 days as holdout")
        try:
            p2 = price.copy()
            p2[:, :, T:] = p2[:, :, T:] * 1.2
            f2 = np.nan_to_num(_run(Policy, dataclasses.replace(pb, price=p2)))
            if f2.shape == f.shape and f2.sum() >= 0.999 * f.sum():
                msgs.append("forecast does not fall when future prices rise 20%: the model ignores the announced price list, or the main model crashed and the fallback is being scored")
            elif f2.shape == f.shape:
                b = f.sum(axis=(1, 2))
                r = f2.sum(axis=(1, 2))[b > 1e-9] / b[b > 1e-9]
                if r.size > 3 and r.max() - r.min() < 1e-3:
                    msgs.append("NOTE: every product reacts identically to a price change (global elasticity only): add strongly shrunk per-product deviations for price and promo (ridge ~20)")
        except Exception:
            pass
    except Exception:
        pass
    return msgs
