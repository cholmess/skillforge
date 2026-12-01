import numpy as np

def stockout_mask(sales, restock, valid):
    # sales, restock: (P,S,T) history; valid: bool mask of usable days
    s = np.nan_to_num(sales)
    r = np.nan_to_num(restock)
    cum = np.cumsum(r - s, axis=2)            # stock change since day 0
    inv0 = -np.minimum(cum.min(axis=2), 0.0)  # smallest start stock keeping inv >= 0
    inv_end = cum + inv0[:, :, None]          # reconstructed end-of-day stock
    cens = (inv_end <= 0.5) & valid           # shelf empty -> sales censored
    frac = cens.sum() / max(valid.sum(), 1)
    if r.sum() <= 0 or frac > 0.6:            # column unusable: do not trust
        return np.zeros_like(valid)
    return cens
