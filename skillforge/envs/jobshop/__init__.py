"""Stochastic job-shop environment (Phase 5).

Lazy import so that `skillforge.envs.jobshop.api` (the only module policy code may import)
stays free of heavy dependencies.
"""


def __getattr__(name):
    if name in ("JobshopEnv", "Env"):  # `Env`: the name make_env() looks up
        from skillforge.envs.jobshop.env import JobshopEnv

        return JobshopEnv
    raise AttributeError(name)
