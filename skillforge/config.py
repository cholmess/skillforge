"""Typed loader for config.yaml."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from skillforge import REPO_ROOT

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EffortConfig(_Strict):
    student: Effort
    competitor: Effort
    teacher: Effort
    mentor: Effort


class SandboxConfig(_Strict):
    timeout_s: float = 60
    memory_mb: int = 1024
    allowed_imports: list[str]


class OvercookedConfig(_Strict):
    horizon: int = 400
    episode_seeds: int = 3
    n_practice_generated: int = 8
    n_test: int = 10
    # Score >= threshold counts as "correct" (score = mean soups delivered). Set before freezing.
    correct_threshold: float | None = None


class JobshopConfig(_Strict):
    n_practice: int = 10
    n_test: int = 10
    cpsat_time_limit_s: float = 60
    # Score is in [0, 1]. Set before freezing.
    correct_threshold: float | None = None


class ForecastConfig(_Strict):
    """Demand forecasting with censored sales. Scale (products, stores, history, horizon) is a
    generator constant, hashed with the env's code."""

    n_practice: int = 10
    n_test: int = 10
    # Score is in [0, 1]. Set before freezing.
    correct_threshold: float | None = None


class InvoicesConfig(_Strict):
    """Invoice extraction: the policy is a parser, `Policy.extract(text) -> dict`."""

    n_practice: int = 10
    n_test: int = 10
    batch_size: int = 25  # invoices per instance. Templates and planted-error rates are generator constants.
    # Score is in [0, 1]. Set before freezing.
    correct_threshold: float | None = None


class DedupeConfig(_Strict):
    """Customer dedup: `Policy.resolve(records) -> dict`. About 1,000 records per instance."""

    n_practice: int = 10
    n_test: int = 10
    # Score is in [0, 1]. Set before freezing.
    correct_threshold: float | None = None


class EnvsConfig(_Strict):
    overcooked: OvercookedConfig
    jobshop: JobshopConfig
    forecast: ForecastConfig
    invoices: InvoicesConfig
    dedupe: DedupeConfig


class ForgeConfig(_Strict):
    round_instances: dict[str, list[int]]  # per env: practice instance indices in each mentor round
    max_attempts: int = 3                  # teacher/mentor tries per version (validation or gate failure)
    skill_max_tokens: int = 12000          # compactness cap for a rendered skill package
    validation_instances: dict[str, list[int]]  # per env: practice indices whose teacher policies check validators.py
    # per env: practice indices the teacher solves before writing v1 (bounds the teacher's cost).
    # An env without an entry uses every practice instance. Must include validation_instances.
    teacher_instances: dict[str, list[int]] = Field(default_factory=dict)
    snippet_max_lines: int = 25            # non-blank lines per snippets/*.py
    package_max_code_lines: int = 120      # non-blank code lines in the whole package (snippets, validators, SKILL.md code)

    # ---- mentor rounds (forge/mentor.py). Haiku's score on one map varies a lot between solves,
    # so a round and its gate compare means over several solves, never single draws.
    round_repeats: int = 3                 # solves per arm x round instance in each mentor round
    gate_repeats: int | None = None        # candidate solves per instance in the gate (None = round_repeats)
    # per env: practice indices the gate scores but whose traces the mentor never sees (generalization
    # check). Must not overlap round_instances. Missing/empty = no held-out maps.
    holdout_instances: dict[str, list[int]] = Field(default_factory=dict)
    # Per instance, the candidate's mean must stay >= baseline mean * (1 - max_regression_frac).
    # Relative to v_k's own mean, so "doing nothing" can't pass on maps where it clears correct_threshold.
    max_regression_frac: float = 0.10
    # The candidate must also improve: mean over gate instances of (candidate - baseline) > min_improvement,
    # with bootstrap probability >= improvement_confidence. False = old "no regression only" gate.
    require_improvement: bool = True
    min_improvement: float = 0.0           # score units of the env
    improvement_confidence: float = 0.90
    bootstrap_resamples: int = 2000
    # The mentor lists its new or changed tips in <new_tips>; more than this is rejected, so each
    # accepted version tests a few tips and the history can attribute their effect. None = no cap.
    max_new_tips: int | None = 3

    @model_validator(mode="after")
    def _validation_within_teacher(self) -> "ForgeConfig":
        for env, idx in self.teacher_instances.items():
            missing = set(self.validation_instances.get(env, [])) - set(idx)
            if missing:
                raise ValueError(f"forge.validation_instances[{env!r}] has {sorted(missing)} outside "
                                 f"forge.teacher_instances[{env!r}]; the teacher must solve them")
        for env, idx in self.holdout_instances.items():
            overlap = set(idx) & set(self.round_instances.get(env, []))
            if overlap:
                raise ValueError(f"forge.holdout_instances[{env!r}] overlaps round_instances at {sorted(overlap)}; "
                                 "the mentor would see held-out maps")
        if self.round_repeats < 1 or (self.gate_repeats is not None and self.gate_repeats < 1):
            raise ValueError("forge.round_repeats and forge.gate_repeats must be >= 1")
        if not 0.0 <= self.max_regression_frac < 1.0:
            raise ValueError("forge.max_regression_frac must be in [0, 1)")
        if not 0.0 < self.improvement_confidence < 1.0:
            raise ValueError("forge.improvement_confidence must be in (0, 1)")
        return self


class ExperimentConfig(_Strict):
    teacher_model: str
    student_model: str
    effort: EffortConfig
    refusal_fallbacks: bool = False
    max_tokens: int = 32000
    max_tool_calls: int = 4
    repeats: int = 3
    arms: list[str]
    mentor_rounds: int = 4
    skill_snapshots: list[int]
    practice_seed_base: int = 1000
    sandbox: SandboxConfig
    envs: EnvsConfig
    forge: ForgeConfig

    def env_view(self, env: str | None = None) -> dict:
        """The design as it applies to one env: shared settings plus only that env's entries.

        Each env is preregistered separately, so editing another env's section (e.g. setting
        job-shop's correct_threshold before its own freeze) must not invalidate this one.
        """
        d = self.model_dump(mode="json")
        if env is not None:
            d["envs"] = {env: d["envs"][env]}
            for k in ("round_instances", "validation_instances", "teacher_instances", "holdout_instances"):
                d["forge"][k] = {env: d["forge"][k].get(env)}
        return d

    def canonical_hash(self, env: str | None = None) -> str:
        blob = json.dumps(self.env_view(env), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()


class RuntimeConfig(_Strict):
    max_usd: float
    concurrency: int = 8
    eval_concurrency: int = 4  # simultaneous sandbox evaluations (CPU-bound)
    max_retries: int = 6
    backoff_base_s: float = 2.0
    backoff_max_s: float = 60.0
    request_timeout_s: float = 900
    runs_dir: str = "runs"


class ModelPrice(_Strict):
    """USD per million tokens."""

    input: float | None = None
    output: float | None = None
    cache_write: float | None = None
    cache_read: float | None = None
    long_context_threshold: int | None = None
    long_input: float | None = None
    long_output: float | None = None
    long_cache_write: float | None = None
    long_cache_read: float | None = None

    def missing(self) -> list[str]:
        base = ["input", "output", "cache_write", "cache_read"]
        names = [n for n in base if getattr(self, n) is None]
        if self.long_context_threshold is not None:
            names += [f"long_{n}" for n in base if getattr(self, f"long_{n}") is None]
        return names


class Config(_Strict):
    experiment: ExperimentConfig
    runtime: RuntimeConfig
    pricing: dict[str, ModelPrice] = Field(default_factory=dict)

    @property
    def runs_dir(self) -> Path:
        p = Path(self.runtime.runs_dir)
        return p if p.is_absolute() else REPO_ROOT / p

    def missing_prices(self, models: list[str]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for m in models:
            price = self.pricing.get(m)
            miss = ["<no entry>"] if price is None else price.missing()
            if miss:
                out[m] = miss
        return out


CONFIG_ENV_VAR = "SKILLFORGE_CONFIG"


def config_path(path: str | Path | None = None) -> Path:
    """Explicit path, else $SKILLFORGE_CONFIG, else <repo>/config.yaml. Relative paths are tried
    against the working directory first, then the repo root."""
    raw = path or os.environ.get(CONFIG_ENV_VAR) or "config.yaml"
    p = Path(raw)
    if not p.is_absolute() and not p.exists():
        p = REPO_ROOT / p
    return p


def load_config(path: str | Path | None = None) -> Config:
    """Load `path`, else $SKILLFORGE_CONFIG (relative paths resolve against the working
    directory, then the repo root), else config.yaml. The pilot runs with
    SKILLFORGE_CONFIG=config.pilot.yaml."""
    path = config_path(path)
    with open(path) as f:
        return Config.model_validate(yaml.safe_load(f))
