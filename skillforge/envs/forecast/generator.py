"""Instance generator for demand forecasting with censored sales.

An instance is a compact set of latent parameters (`params`, JSON-friendly, never containing the
generation seed): per-product base demand, seasonality, trend, price elasticity, promo lift,
launch day, restock coverage, the promo calendar, store scales and the regime's shifts.
`realize(params)` expands it into the arrays: true (uncensored) demand with negative-binomial noise,
the stock process that censors it into sales, and the leaking `restock_qty` column.

Planted traps (see SKILLFORGE_4CASES_PLAN.md 6.3):
  1. censored sales: a weekly restock sized from realized demand makes late-week stockouts, so
     zero/low sales are not zero demand;
  2. `restock_qty` is decided after seeing demand: very predictive in history, NaN in the future;
  3. cold start: ~15% of the products launched in the last 30 days of the history, and a launch
     comes with an introductory spike that decays (learnable from products launched mid-history);
  4. test regime shift: announced price increases, a store closing in the horizon, more stockouts;
     regular price changes in the history make the price response learnable beyond promos;
  6. a post-promo dip, strong yearly seasonality and chronically under-stocked products, so a
     level taken from recent sales is biased;
  5. random validation leaks across time; only a temporal split gives an honest estimate.
"""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np

P, S, T, H = 40, 5, 730, 28
D = T + H
N_CATEGORIES = 5

REGIMES: dict[str, dict[str, Any]] = {
    # short_frac of the products are chronically under-stocked (cover_short), the rest are not.
    "practice": {"cover": (0.95, 1.20), "short_frac": 0.35, "cover_short": (0.55, 0.80),
                 "hike_frac": 0.0, "hike": (0.0, 0.0), "closure": False},
    "test": {"cover": (0.90, 1.10), "short_frac": 0.50, "cover_short": (0.50, 0.75),
             "hike_frac": 0.40, "hike": (0.15, 0.35), "closure": True},
}
MID_LAUNCH_FRAC = 0.20   # launched somewhere inside the history: makes the launch curve learnable
DIP_DAYS = 5             # post-promo dip (pull-forward) length
COLD_FRAC = 0.15


def derive_seed(*parts: Any) -> int:
    h = hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16)


def generate(seed: int, regime: str) -> dict[str, Any]:
    """Deterministic: same seed and regime -> same params. The seed itself is not stored."""
    R = REGIMES[regime]
    rng = np.random.default_rng(derive_seed("forecast-gen", regime, seed))
    n_cold = round(COLD_FRAC * P)
    n_mid = round(MID_LAUNCH_FRAC * P)
    order = rng.permutation(P)
    cold, mid = order[:n_cold], order[n_cold:n_cold + n_mid]
    launch = np.zeros(P, dtype=int)
    launch[cold] = rng.integers(T - 30, T - 5, n_cold)
    launch[mid] = rng.integers(100, 600, n_mid)
    cover = rng.uniform(*R["cover"], P)
    short = rng.choice(P, round(R["short_frac"] * P), replace=False)
    cover[short] = rng.uniform(*R["cover_short"], len(short))
    steps = []  # per product: regular (non-promo) price changes in the history, [day, factor]
    for _ in range(P):
        steps.append([[int(rng.integers(60, T - 60)), round(float(rng.uniform(0.9, 1.15)), 3)]
                      for _ in range(int(rng.integers(0, 3)))])

    promo = []  # per product: list of [start, length] blocks over all D days
    for _ in range(P):
        blocks, t = [], int(rng.integers(0, 30))
        while t < D:
            ln = int(rng.integers(3, 11))
            blocks.append([t, ln])
            t += ln + int(rng.integers(15, 70))   # about 13% of days are promo days
        promo.append(blocks)

    cat = rng.integers(0, N_CATEGORIES, P)
    cat_peak = rng.integers(0, 7, N_CATEGORIES)
    cat_phase = rng.integers(0, 365, N_CATEGORIES)
    hike = np.zeros(P)
    n_hike = round(R["hike_frac"] * P)
    if n_hike:
        idx = rng.choice(P, n_hike, replace=False)
        hike[idx] = rng.uniform(*R["hike"], n_hike)
    closed_store = int(rng.integers(0, S)) if R["closure"] else -1

    params = {
        "regime": regime, "n_products": P, "n_stores": S, "history_days": T, "horizon": H,
        "start_dow": int(rng.integers(0, 7)), "start_doy": int(rng.integers(0, 365)),
        "base": np.clip(rng.lognormal(np.log(6.0), 0.8, P), 0.8, 60.0).round(3).tolist(),
        "store_scale": rng.uniform(0.6, 1.6, S).round(3).tolist(),
        "category": cat.tolist(),
        "w_amp": rng.uniform(0.1, 0.5, P).round(3).tolist(),
        "w_peak": cat_peak[cat].tolist(),
        "y_amp": rng.uniform(0.2, 0.6, P).round(3).tolist(),
        "y_phase": ((cat_phase[cat] + rng.integers(-15, 16, P)) % 365).tolist(),
        "growth": rng.normal(0.0, 0.15, P).round(3).tolist(),
        "elasticity": rng.uniform(0.8, 2.0, P).round(3).tolist(),
        "promo_lift": rng.uniform(1.2, 2.2, P).round(3).tolist(),
        "promo_disc": rng.uniform(0.10, 0.30, P).round(3).tolist(),
        "ref_price": rng.uniform(2.0, 30.0, P).round(2).tolist(),
        "launch": launch.tolist(),
        "launch_boost": rng.uniform(0.8, 2.0, P).round(3).tolist(),   # introductory spike, decays
        "launch_tau": rng.uniform(7.0, 14.0, P).round(2).tolist(),
        "promo_dip": rng.uniform(0.70, 0.90, P).round(3).tolist(),    # demand factor after a promo
        "price_steps": steps,
        "cover": cover.round(3).tolist(),
        "restock_offset": rng.integers(0, 7, P).tolist(),
        "dispersion": float(rng.uniform(6.0, 12.0)),
        "price_hike": hike.round(3).tolist(),   # applies from day T on (announced in `price`)
        "closed_store": closed_store,           # closed from day T + 7 on, -1 if none
        "promo_blocks": promo,
        "noise_key": derive_seed("forecast-noise", regime, seed),
    }
    return params


def _arrays(params: dict[str, Any]) -> dict[str, np.ndarray]:
    """Deterministic latent structure: calendar, promos, prices, open flags, expected demand mu."""
    f = lambda k: np.asarray(params[k], dtype=float)  # noqa: E731
    t = np.arange(D)
    dow = (params["start_dow"] + t) % 7
    doy = (params["start_doy"] + t) % 365
    promo = np.zeros((P, D))
    for p, blocks in enumerate(params["promo_blocks"]):
        for s0, ln in blocks:
            promo[p, s0:s0 + ln] = 1.0
    launch = np.asarray(params["launch"])
    launched = (t[None, :] >= launch[:, None]).astype(float)               # (P, D)
    age = t[None, :] - launch[:, None]
    launch_f = 1 + np.where((launch[:, None] > 0) & (age >= 0),
                            f("launch_boost")[:, None] * np.exp(-np.maximum(age, 0) / f("launch_tau")[:, None]), 0.0)
    since = np.full((P, D), 99)   # days since the last promo ended (0 during a promo)
    reg = np.ones((P, D))         # regular price level relative to ref_price
    for p in range(P):
        for s0, ln in params["promo_blocks"][p]:
            e = s0 + ln
            since[p, e:e + DIP_DAYS] = np.arange(1, DIP_DAYS + 1)[:max(0, min(DIP_DAYS, D - e))]
        since[p, promo[p] > 0] = 0
        for day, fac in params["price_steps"][p]:
            reg[p, day:] *= fac
    dip = np.where((since >= 1) & (since <= DIP_DAYS), f("promo_dip")[:, None], 1.0)
    open_ = np.ones((S, D))
    if params["closed_store"] >= 0:
        open_[params["closed_store"], T + 7:] = 0.0
    weekly = 1 + f("w_amp")[:, None] * np.cos(2 * np.pi * (dow[None, :] - f("w_peak")[:, None]) / 7)
    yearly = 1 + f("y_amp")[:, None] * np.sin(2 * np.pi * (doy[None, :] - f("y_phase")[:, None]) / 365)
    trend = np.exp(f("growth")[:, None] * t[None, :] / 365)
    ratio = reg * (1 - f("promo_disc")[:, None] * promo) * (1 + f("price_hike")[:, None] * (t[None, :] >= T))
    base_ps = f("base")[:, None] * f("store_scale")[None, :]               # (P, S)
    mu_pd = (weekly * yearly * trend * launch_f * dip * f("promo_lift")[:, None] ** promo
             * ratio ** (-f("elasticity")[:, None]))
    mu = base_ps[:, :, None] * mu_pd[:, None, :] * open_[None, :, :] * launched[:, None, :]
    price = np.broadcast_to((f("ref_price")[:, None] * ratio)[:, None, :], (P, S, D)).copy()
    return {"dow": dow, "doy": doy, "promo": np.broadcast_to(promo[:, None, :], (P, S, D)).copy(),
            "is_open": open_, "launched": launched, "launch_f": launch_f,
            "age": np.where(launch[:, None] > 0, age, 999), "since_promo": since, "mu": mu, "price": price,
            "category": np.asarray(params["category"])}


def _draw_demand(mu: np.ndarray, k: float, rng: np.random.Generator) -> np.ndarray:
    return rng.poisson(rng.gamma(k, mu / k)).astype(float)


def realize(params: dict[str, Any]) -> dict[str, np.ndarray]:
    """Expand params into arrays. `demand` is the true demand over all D days (the future part is
    the base realization; scoring redraws futures with `future_demand`). `sales` is censored."""
    a = _arrays(params)
    rng = np.random.default_rng(params["noise_key"])
    demand = _draw_demand(a["mu"], params["dispersion"], rng)
    sales = np.zeros((P, S, T))
    restock = np.zeros((P, S, D))
    stockout = np.zeros((P, S, T), dtype=bool)
    stock = np.zeros((P, S))
    off = np.asarray(params["restock_offset"])
    cover = np.asarray(params["cover"])
    for t in range(T):
        due = ((t - off) % 7 == 0)                      # (P,) products restocked today
        if due.any():
            # the leak: the delivery is sized from the demand actually realized over the week
            week = demand[:, :, t:t + 7].sum(axis=2)
            qty = np.round(cover[:, None] * week)
            qty = np.where(due[:, None], qty, 0.0)
            stock = np.where(due[:, None], qty, stock)
            restock[:, :, t] = qty
        sold = np.minimum(demand[:, :, t], stock)
        stockout[:, :, t] = demand[:, :, t] > sold
        stock = stock - sold
        sales[:, :, t] = sold
    sales_obs = np.where(a["launched"][:, None, :T] > 0, sales, np.nan)
    restock[:, :, T:] = np.nan
    return {**a, "demand": demand, "sales": sales_obs, "stockout": stockout, "restock_qty": restock}


def future_demand(params: dict[str, Any], real: dict[str, np.ndarray], scen_seed: int) -> np.ndarray:
    """True demand for days T..T+H-1 under one scoring scenario (a fresh draw around mu)."""
    rng = np.random.default_rng(derive_seed("forecast-future", scen_seed))
    return _draw_demand(real["mu"][:, :, T:], params["dispersion"], rng)
