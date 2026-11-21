"""Test runner. The only module allowed to load hidden test seeds.

Phase 1 provides the preregistration gate; the full runner (arms x instances x repeats)
arrives in Phase 3.
"""

from __future__ import annotations

from skillforge.config import Config
from skillforge.prereg import load_test_seeds, require_frozen


def check_preregistration(env: str, cfg: Config, **kw) -> list[int]:
    """Refuse to run unless prereg/<env> matches config and code; return the test seeds."""
    require_frozen(env, cfg, **kw)
    return load_test_seeds(env, cfg, **kw)
