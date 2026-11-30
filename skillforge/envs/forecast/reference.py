"""Reference forecasts: seasonal-naive (score 0) and the best known model with hindsight (score 1).

Two reference models are fitted OUTSIDE the sandbox on the history of the instance, both with
the hindsight stockout mask (days where demand was not censored):
  1. gradient boosting (scikit-learn) on calendar, promo, price and launch-age features;
  2. a structural log-linear model per product (weekday, yearly, promo, post-promo dip, price
     elasticity, trend) with a pooled launch curve and category pooling for new products.
The reference is whichever of the two, or their average, has the lowest WAPE against the EXPECTED future demand (known only to
the generator), like job-shop's min(CP-SAT, best rule). Cached per instance. It is "best known",
not optimal, and it is never shown to the arms, the teacher or the mentor.

    score = 1 - (WAPE - WAPE_ref) / max(WAPE_naive - WAPE_ref, eps), clipped to [0, 1]
"""

from __future__ import annotations

import hashlib
import json
import warnings
from pathlib import Path
from typing import Any

import numpy as np

from skillforge.envs.forecast import generator as gen

T, H = gen.T, gen.H
CACHE_VERSION = 3


def wape(forecast: np.ndarray, demand: np.ndarray) -> float:
    return float(np.abs(forecast - demand).sum() / max(float(demand.sum()), 1e-9))


def score(w: float, w_ref: float, w_naive: float, eps: float = 1e-6) -> float:
    return float(min(1.0, max(0.0, 1.0 - (w - w_ref) / max(w_naive - w_ref, eps))))


def naive_forecast(real: dict[str, np.ndarray]) -> np.ndarray:
    """Mean sales on the same weekday over the last 4 weeks (the product-store mean if all NaN),
    zero on days the store is announced closed."""
    sales = real["sales"]
    out = np.zeros((gen.P, gen.S, H))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        overall = np.nan_to_num(np.nanmean(sales[:, :, -28:], axis=2))
    for h in range(H):
        d = T + h
        days = [T - 28 + i for i in range(28) if real["dow"][T - 28 + i] == real["dow"][d]]
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            v = np.nanmean(sales[:, :, days], axis=2)
        out[:, :, h] = np.where(np.isfinite(v), v, overall)
    return out * real["is_open"][None, :, T:]   # nobody forecasts sales for a closed store


def _features(real: dict[str, np.ndarray], days: np.ndarray, level: np.ndarray, pref: np.ndarray) -> np.ndarray:
    n = len(days)
    pi, si = np.meshgrid(np.arange(gen.P), np.arange(gen.S), indexing="ij")
    cols = {
        "prod": np.repeat(pi[:, :, None], n, 2), "store": np.repeat(si[:, :, None], n, 2),
        "cat": np.repeat(real["category"][:, None, None], gen.S, 1).repeat(n, 2),
        "dow": np.broadcast_to(real["dow"][days], (gen.P, gen.S, n)),
        "doy_s": np.broadcast_to(np.sin(2 * np.pi * real["doy"][days] / 365), (gen.P, gen.S, n)),
        "doy_c": np.broadcast_to(np.cos(2 * np.pi * real["doy"][days] / 365), (gen.P, gen.S, n)),
        "promo": real["promo"][:, :, days],
        "price": real["price"][:, :, days] / pref[:, :, None],
        "open": np.broadcast_to(real["is_open"][:, days], (gen.P, gen.S, n)),
        "age": np.repeat(np.minimum(real["age"][:, days], 60)[:, None, :], gen.S, 1),
        "since_promo": np.repeat(np.minimum(real["since_promo"][:, days], 10)[:, None, :], gen.S, 1),
    }
    return np.stack([np.asarray(v, dtype=float).reshape(-1) for v in cols.values()], axis=1)


def gb_forecast(real: dict[str, np.ndarray]) -> np.ndarray:
    from sklearn.ensemble import HistGradientBoostingRegressor

    sales = real["sales"]
    ok = np.isfinite(sales) & ~real["stockout"] & (real["is_open"][None, :, :T] > 0)  # (P,S,T) uncensored
    recent = np.zeros_like(ok)
    recent[:, :, -90:] = ok[:, :, -90:]
    # hindsight: the level is taken net of the launch spike
    s0 = np.where(ok, sales, 0.0) / real["launch_f"][:, None, :T]
    level = np.where(recent.sum(2) > 0, (s0 * recent).sum(2) / np.maximum(recent.sum(2), 1),
                     s0.sum(2) / np.maximum(ok.sum(2), 1))
    level = np.maximum(level, 0.05)
    pref = np.median(real["price"][:, :, :T], axis=2)

    days = np.arange(T)
    X = _features(real, days, level, pref)
    y = (np.where(ok, sales, 0.0) / level[:, :, None]).reshape(-1)
    m = ok.reshape(-1)
    cat_idx = [0, 1, 2, 3]
    model = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.08, max_leaf_nodes=31,
                                          categorical_features=cat_idx, random_state=0)
    model.fit(X[m], y[m])
    fut = np.arange(T, T + H)
    pred = model.predict(_features(real, fut, level, pref)).reshape(gen.P, gen.S, H)
    return np.maximum(pred, 0.0) * level[:, :, None] * real["is_open"][None, :, T:]


def structural_forecast(real: dict[str, np.ndarray]) -> np.ndarray:
    """Per-product log-linear model on store-averaged uncensored sales; see module docstring."""
    Pn, Sn, Dn = gen.P, gen.S, gen.D
    sales, dow, doy = real["sales"], real["dow"], real["doy"]
    obs = np.isfinite(sales)
    ok = obs & ~real["stockout"] & (real["is_open"][None, :, :T] > 0)
    y = np.where(ok, sales, np.nan)
    promo, since = real["promo"][:, 0, :], real["since_promo"]
    dipf = ((since >= 1) & (since <= gen.DIP_DAYS)).astype(float)
    price = real["price"][:, 0, :]
    lp = np.log(price / np.median(price[:, :T], axis=1, keepdims=True))
    lp_reg = np.where(promo > 0, 0.0, lp)                 # regular price moves; promo has its own term
    isnew = real["age"][:, 0] != 999
    age = real["age"]

    def X(q: int, days: np.ndarray) -> np.ndarray:
        return np.column_stack([
            np.ones(len(days)), *[(dow[days] == k).astype(float) for k in range(1, 7)],
            np.sin(2 * np.pi * doy[days] / 365), np.cos(2 * np.pi * doy[days] / 365),
            promo[q, days], dipf[q, days], lp_reg[q, days], days / 365.0])

    def nmean(a, axis):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return np.nanmean(a, axis=axis)

    fits: dict[int, tuple] = {}
    num, den = np.zeros(61), np.zeros(61)
    hist = np.arange(T)
    for q in range(Pn):
        use = hist[((age[q, :T] > 45) | ~isnew[q]) & obs[q, 0, :]]
        if len(use) < 120:
            continue
        ym = nmean(y[q][:, use], 0)
        scale = nmean(y[q][:, use], 1)
        scale = np.nan_to_num(scale / np.nanmean(scale), nan=1.0)
        g = np.isfinite(ym)
        A, b = X(q, use)[g], np.log(np.maximum(ym[g], 0.05))
        w = np.linalg.solve(A.T @ A + 1e-2 * np.eye(A.shape[1]), A.T @ b)
        corr = float(np.mean(ym[g]) / np.mean(np.exp(A @ w)))
        fits[q] = (w, scale, corr)
        if isnew[q]:                                      # launch curve: actual / fitted, by age
            early = hist[(age[q, :T] >= 0) & (age[q, :T] <= 60)]
            act = nmean(y[q][:, early], 0)
            gg = np.isfinite(act)
            np.add.at(num, age[q, early][gg], act[gg])
            np.add.at(den, age[q, early][gg], (np.exp(X(q, early) @ w) * corr)[gg])
    curve = np.where(den > 0, num / np.maximum(den, 1e-9), 1.0)
    curve = np.maximum([curve[max(0, i - 2):i + 3].mean() for i in range(61)], 1.0)

    fut = np.arange(T, Dn)
    all_w = np.mean([f[0] for f in fits.values()], axis=0)
    out = np.zeros((Pn, Sn, H))
    for q in range(Pn):
        if q in fits:
            w, scale, corr = fits[q]
            base = np.exp(X(q, fut) @ w) * corr
            if isnew[q]:
                base = base * curve[np.clip(age[q, fut], 0, 60)]
            out[q] = scale[:, None] * base[None, :]
        else:                                             # cold start: category shape, own level
            ws = [fits[k][0] for k in fits if real["category"][k] == real["category"][q]]
            w = np.mean(ws, axis=0) if ws else all_w
            days = hist[obs[q, 0, :]]
            shape = np.exp(X(q, days) @ w) * curve[np.clip(age[q, days], 0, 60)]
            yy = y[q][:, days]
            lvl = np.nansum(yy, axis=1) / np.maximum((np.isfinite(yy) * shape[None, :]).sum(1), 1e-9)
            out[q] = lvl[:, None] * (np.exp(X(q, fut) @ w) * curve[np.clip(age[q, fut], 0, 60)])[None, :]
    return np.maximum(out, 0.0) * real["is_open"][None, :, T:]


def references(params: dict[str, Any], cache_dir: Path | None = None, real: dict | None = None) -> dict[str, np.ndarray]:
    """{'ref': (P,S,H), 'naive': (P,S,H)} forecasts, cached per instance."""
    key = hashlib.sha256(json.dumps({"p": params, "v": CACHE_VERSION}, sort_keys=True).encode()).hexdigest()[:32]
    f = Path(cache_dir) / f"{key}.npz" if cache_dir else None
    if f is not None and f.exists():
        z = np.load(f)
        return {"ref": z["ref"], "naive": z["naive"]}
    real = real if real is not None else gen.realize(params)
    mu = real["mu"][:, :, T:]
    cands = {"gb": gb_forecast(real), "structural": structural_forecast(real)}
    cands["blend"] = 0.5 * (cands["gb"] + cands["structural"])
    best = min(cands, key=lambda k: wape(cands[k], mu))
    out = {"ref": cands[best], "naive": naive_forecast(real)}
    if f is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        np.savez(f, **out)
    return out
