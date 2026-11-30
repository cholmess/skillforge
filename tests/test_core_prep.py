"""Core PR for the four-case plan: env registration, new env configs, sandbox imports, cost knobs."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from skillforge import REPO_ROOT
from skillforge.config import ForgeConfig, load_config
from skillforge.envs import ENV_NAMES, make_env

NEW_IMPORTS = {"re", "json", "decimal", "datetime", "statistics", "unicodedata", "difflib"}


@pytest.mark.parametrize("name", ["config.yaml", "config.pilot.yaml"])
def test_configs_cover_every_registered_env(name):
    ex = load_config(REPO_ROOT / name).experiment
    for env in ENV_NAMES:
        ec = getattr(ex.envs, env)
        assert ec.correct_threshold is None or env == "overcooked"  # set by each owner before freezing
        n_practice = getattr(ec, "n_practice", None)
        for k in ("round_instances", "validation_instances"):
            idx = getattr(ex.forge, k).get(env)
            assert idx, f"{name}: forge.{k} has no entry for {env}"
            if n_practice is not None:
                assert max(idx) < n_practice, f"{name}: forge.{k}[{env}] out of range"
    assert NEW_IMPORTS <= set(ex.sandbox.allowed_imports)


def test_pilot_cost_settings():
    c = load_config(REPO_ROOT / "config.pilot.yaml")
    assert c.runtime.max_usd == 10.0
    # the teacher is bounded on every env except Overcooked, which solves all practice instances
    assert set(c.experiment.forge.teacher_instances) == set(ENV_NAMES) - {"overcooked"}


def test_teacher_instances_must_cover_validation_instances():
    with pytest.raises(ValidationError, match="outside"):
        ForgeConfig(round_instances={"jobshop": [0]}, validation_instances={"jobshop": [0, 3]},
                    teacher_instances={"jobshop": [0, 1, 2]})


def test_per_env_hash_ignores_other_envs_teacher_instances(cfg):
    before = cfg.experiment.canonical_hash("jobshop")
    cfg.experiment.forge.teacher_instances["invoices"] = [0, 1]
    assert cfg.experiment.canonical_hash("jobshop") == before
    cfg.experiment.forge.teacher_instances["jobshop"] = [0, 1, 2]
    assert cfg.experiment.canonical_hash("jobshop") != before


@pytest.mark.parametrize("env", ["forecast", "invoices", "dedupe"])
def test_new_envs_registered(cfg, env):
    assert env in ENV_NAMES
    try:
        assert make_env(env, cfg).name == env
    except NotImplementedError:
        pass  # registered; the owner's package is not on this branch yet


def test_cli_choices_follow_registry():
    import argparse

    from skillforge.forge import run_forge
    from skillforge.harness import run_practice, run_test

    for mod in (run_forge, run_practice, run_test):
        captured = {}
        orig = argparse.ArgumentParser.parse_args

        def grab(self, *a, **kw):
            captured["choices"] = next(x.choices for x in self._actions if "--env" in x.option_strings)
            raise SystemExit(0)

        argparse.ArgumentParser.parse_args = grab
        try:
            with pytest.raises(SystemExit):
                mod.main([])
        finally:
            argparse.ArgumentParser.parse_args = orig
        assert tuple(captured["choices"]) == ENV_NAMES
