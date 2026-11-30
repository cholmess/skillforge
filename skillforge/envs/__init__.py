from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

from skillforge.envs.base import Environment, EvalResult, Instance

if TYPE_CHECKING:
    from skillforge.config import Config

__all__ = ["Environment", "EvalResult", "Instance", "ENV_NAMES", "make_env"]

ENV_NAMES = ("overcooked", "jobshop", "forecast", "invoices", "dedupe")


def make_env(name: str, cfg: "Config", **kw) -> Environment:
    """Build an environment by name: the package `skillforge.envs.<name>` must expose `Env`.

    Discovery by convention means adding an env never edits this (preregistered, shared) file.
    Imports lazily: each env pulls in heavy dependencies.
    """
    if name not in ENV_NAMES:
        raise ValueError(f"unknown env {name!r}; expected one of {ENV_NAMES}")
    try:
        mod = importlib.import_module(f"skillforge.envs.{name}")
    except ModuleNotFoundError as e:
        if e.name == f"skillforge.envs.{name}":
            raise NotImplementedError(f"env {name!r} is not built yet") from e
        raise
    return mod.Env(cfg, **kw)
