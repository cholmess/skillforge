"""Customer dedup / entity resolution environment (plan section 6.5).

Lazy import so that `skillforge.envs.dedupe.api` (the only module policy code may import)
stays free of heavy dependencies.
"""


def __getattr__(name):
    if name in ("DedupeEnv", "Env"):  # `Env`: the name make_env() looks up
        from skillforge.envs.dedupe.env import DedupeEnv

        return DedupeEnv
    raise AttributeError(name)
