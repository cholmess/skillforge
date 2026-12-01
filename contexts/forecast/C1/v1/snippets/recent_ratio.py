import numpy as np

def recent_ratio(y_imputed, mu, valid, W=56, k=30.0, lo=0.5, hi=2.0):
    # per-series level correction from the last W history days, shrunk to 1
    v = valid[:, :, -W:]
    num = (y_imputed[:, :, -W:] * v).sum(axis=2)
    den = (mu[:, :, -W:] * v).sum(axis=2)
    return np.clip((num + k) / (den + k), lo, hi)[:, :, None]
