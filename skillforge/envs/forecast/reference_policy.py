"""A decent hand-written policy (the dry-run policy): level, weekday profile, promo lift, open flags.
Not the score-1 reference (that is gradient boosting, see reference.py)."""

import numpy as np

from skillforge.envs.forecast.api import Problem


class Policy:
    def __init__(self, problem: Problem):
        self.p = problem

    def forecast(self):
        p = self.p
        T, H, W = p.history_days, p.horizon, 56
        s = p.sales[:, :, T - W:]
        pr = p.promo[:, :, T - W:T]
        calm = np.where(pr == 0, s, np.nan)
        level = np.nanmean(calm, axis=2)
        level = np.where(np.isfinite(level), level, np.nanmean(s, axis=2))
        level = np.nan_to_num(level)
        # weekday profile from the last 8 weeks, shared across stores per product
        ratio = np.nan_to_num(calm / np.maximum(level[:, :, None], 1e-6), nan=np.nan)
        prof = np.ones((p.n_products, 7))
        dws = p.dow[T - W:T]
        for d in range(7):
            col = np.nanmean(ratio[:, :, dws == d], axis=(1, 2))
            prof[:, d] = np.where(np.isfinite(col), col, 1.0)
        # promo lift per product over the whole history
        full, fpr = p.sales, p.promo[:, :, :T]
        on = np.nanmean(np.where(fpr > 0, full, np.nan), axis=(1, 2))
        off = np.nanmean(np.where(fpr == 0, full, np.nan), axis=(1, 2))
        lift = np.where(np.isfinite(on / off) & (off > 0), on / off, 1.0)
        out = np.zeros((p.n_products, p.n_stores, H))
        for h in range(H):
            d = T + h
            f = level * prof[:, p.dow[d]][:, None]
            f = f * np.where(p.promo[:, :, d] > 0, lift[:, None], 1.0)
            out[:, :, h] = f * p.is_open[None, :, d]
        return out
