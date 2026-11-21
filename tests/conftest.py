from __future__ import annotations

import pytest

from skillforge import REPO_ROOT
from skillforge.config import Config, ModelPrice, load_config


@pytest.fixture
def cfg(tmp_path) -> Config:
    """Real config.yaml with test-only prices and an isolated runs dir."""
    c = load_config(REPO_ROOT / "config.yaml")  # never $SKILLFORGE_CONFIG
    c.runtime.runs_dir = str(tmp_path / "runs")
    c.pricing = {
        "claude-fable-5-2": ModelPrice(input=8.0, output=40.0, cache_write=10.0, cache_read=0.2),
        "claude-haiku-5-5": ModelPrice(
            input=0.1, output=0.5, cache_write=0.125, cache_read=0.01,
            long_context_threshold=100_000,
            long_input=0.5, long_output=2.5, long_cache_write=0.625, long_cache_read=0.05,
        ),
    }
    return c
