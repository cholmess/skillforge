import numpy as np

def cond_mean_ge(s, mu, phi=1.0):
    # approx E[D | D >= s] for a count with mean mu, variance phi*mu
    mu = np.maximum(mu, 1e-6)
    sig = np.sqrt(mu * phi)
    z = np.clip((s - 0.5 - mu) / sig, -8.0, 8.0)
    x = np.abs(z) / np.sqrt(2.0)
    t = 1.0 / (1.0 + 0.3275911 * x)
    poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741
           + t * (-1.453152027 + t * 1.061405429))))
    q = 0.5 * poly * np.exp(-x * x)           # upper tail P(Z > |z|)
    q = np.where(z >= 0, q, 1.0 - q)
    haz = np.exp(-0.5 * z * z) / np.sqrt(2 * np.pi) / np.maximum(q, 1e-12)
    haz = np.where(z > 4.0, z + 1.0 / np.maximum(z, 1.0), haz)
    return np.maximum(mu + sig * haz, s)      # use as target on censored days
