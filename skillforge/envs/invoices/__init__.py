"""Invoice extraction environment (case 4).

Lazy import so that `skillforge.envs.invoices.api` (the only module policy code may import)
stays free of heavy dependencies.
"""


def __getattr__(name):
    if name in ("InvoicesEnv", "Env"):  # `Env`: the name make_env() looks up
        from skillforge.envs.invoices.env import InvoicesEnv

        return InvoicesEnv
    raise AttributeError(name)
