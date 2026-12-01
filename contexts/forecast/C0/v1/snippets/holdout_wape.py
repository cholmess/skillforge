import numpy as np

def holdout_wape(fc, sales, is_open, censored, T, H=28):
    # fc: forecast for days T-H..T-1 from a model fitted on days < T-H
    act = sales[:, :, T - H:T]
    m = np.isfinite(act) & (is_open[None, :, T - H:T] > 0)
    m &= ~censored[:, :, T - H:T]             # sales != demand on stockout days
    a = np.nan_to_num(act)
    return np.abs(fc - a)[m].sum() / max(a[m].sum(), 1e-9)
