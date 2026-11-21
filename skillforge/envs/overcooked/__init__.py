"""Overcooked-AI environment (Phase 2).

Import the env lazily so that `skillforge.envs.overcooked.api` (the only module policy code
may import) stays free of overcooked-ai and numpy imports.
"""


def __getattr__(name):
    if name in ("OvercookedEnv", "Env"):  # `Env`: the name make_env() looks up
        from skillforge.envs.overcooked.env import OvercookedEnv

        return OvercookedEnv
    raise AttributeError(name)
