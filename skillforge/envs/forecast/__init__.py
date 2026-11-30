"""Demand forecasting with censored sales (case 3).

Lazy import so that `skillforge.envs.forecast.api` (the only module policy code may import)
stays free of heavy dependencies.
"""


def __getattr__(name):
    if name in ("ForecastEnv", "Env"):  # `Env`: the name make_env() looks up
        from skillforge.envs.forecast.env import ForecastEnv

        return ForecastEnv
    raise AttributeError(name)
