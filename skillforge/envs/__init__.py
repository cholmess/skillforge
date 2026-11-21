from __future__ import annotations

from typing import TYPE_CHECKING

from skillforge.envs.base import Environment, EvalResult, Instance

if TYPE_CHECKING:
    from skillforge.config import Config

__all__ = ["Environment", "EvalResult", "Instance", "ENV_NAMES", "make_env"]

ENV_NAMES = ("overcooked", "jobshop")


def make_env(name: str, cfg: "Config", **kw) -> Environment:
    """Build an environment by name. Imports lazily: each env pulls in heavy dependencies."""
    if name == "overcooked":
        from skillforge.envs.overcooked import OvercookedEnv

        return OvercookedEnv(cfg, **kw)
    if name == "jobshop":
        raise NotImplementedError("job-shop arrives in Phase 5")
    raise ValueError(f"unknown env {name!r}; expected one of {ENV_NAMES}")
