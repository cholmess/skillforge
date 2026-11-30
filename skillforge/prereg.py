"""Preregistration: freeze the design before any teaching run, verify it before any test run.

Layout (one self-contained freeze per environment, so job-shop can be frozen later in
Phase 5 without touching the Overcooked freeze):

    prereg/<env>/frozen.json       design: experiment config, arms, seeds, analysis plan, code hashes
    prereg/<env>/test_seeds.json   hidden test seeds (only run_test.py may load them)
    prereg/<env>/MANIFEST.sha256   sha256 of the two files above and of every hashed source file

`verify()` recomputes everything; run_test refuses to run on any mismatch.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import secrets
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skillforge import REPO_ROOT
from skillforge.config import Config

PREREG_DIR = REPO_ROOT / "prereg"

# Code that determines what gets measured. Changing any of it after freezing invalidates the run.
SHARED_HASHED_PATHS = [
    "config.yaml#experiment",  # experiment section, shared keys + this env's entries only
    "skillforge/__init__.py",
    "skillforge/config.py",
    "skillforge/prereg.py",
    "skillforge/envs/__init__.py",
    "skillforge/envs/base.py",
    "skillforge/sandbox",
    "skillforge/llm",
    "skillforge/harness",
    "skillforge/arms",
    "skillforge/forge",
    "skillforge/analysis",
]

ANALYSIS_PLAN = {
    "primary_metric": "mean score per arm over test instances x repeats (invalid = 0)",
    "ci": "bootstrap 95% CI, 10000 resamples, resampling instances (paired across arms)",
    "contrasts": {
        "uplift": "C1 - A",
        "mentor_value": "C1 - C0",
        "beyond_context": "C1 - B_docs",
        "vs_upskill": "C1 - U",
        "gap_to_frontier": "C1 - D",
    },
    "learning_curve": "C1 at skill snapshots v1, v3, v5",
    "cost_per_correct": "per arm: total marginal cost of its solves (every API call of every solve, "
                        "invalid results included) / number of results with score >= correct_threshold",
    "break_even": "C0 = all calls of the forge run (teacher, mentor, C0/C1 practice rounds, gates); "
                  "C_F = cost per correct for D; C_H = cost per correct for C1 at its last snapshot; "
                  "N* = ceil(C0 / (C_F - C_H)) correct results; totals reported at 100, 1000, 10000; "
                  "'no break-even' if C1 has no correct result (quality threshold not met) or C_H >= C_F",
    "noise_check": "C1@v1 vs C0 (identical context, skill v1): expected to include 0",
    "exclusions": "results with infrastructure errors (API failures after retries) are excluded and rerun; "
                  "invalid policies count as 0",
    "claims": "never call a result superior unless its 95% CI excludes zero",
}


HASHED_SUFFIXES = {".py", ".md"}


class PreregError(RuntimeError):
    pass


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha256_text_file(f: Path) -> str:
    """Hash with line endings normalized to LF, so a prereg frozen on a Windows checkout
    (git autocrlf: CRLF on disk) verifies on Linux/macOS and vice versa."""
    return _sha256_bytes(f.read_bytes().replace(b"\r\n", b"\n"))


def _hash_entry(entry: str, root: Path, cfg: Config | None, env: str | None = None) -> dict[str, str]:
    """Hash one SHARED_HASHED_PATHS entry into {relative_path: sha256}."""
    if entry == "config.yaml#experiment":
        if cfg is None:
            raise PreregError("config required to hash the experiment section")
        return {entry: cfg.experiment.canonical_hash(env)}
    p = root / entry
    if p.is_file():
        return {entry: _sha256_text_file(p)}
    if p.is_dir():
        return {
            # POSIX keys: the manifest must be identical on every OS
            f.relative_to(root).as_posix(): _sha256_text_file(f)
            for f in sorted(p.rglob("*"))
            # .md: the B_docs corpus (skillforge/envs/<env>/b_docs_corpus) determines that arm's context
            if f.is_file() and f.suffix in HASHED_SUFFIXES and "__pycache__" not in f.parts
        }
    return {}  # not written yet (e.g. arms/ before Phase 3) -> recorded as absent


def code_hashes(env: str, cfg: Config, root: Path = REPO_ROOT) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in SHARED_HASHED_PATHS + [f"skillforge/envs/{env}"]:
        out.update(_hash_entry(entry, root, cfg, env))
    return out


def _git(*args: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def practice_seeds(cfg: Config, env: str) -> list[int]:
    envcfg = getattr(cfg.experiment.envs, env)
    n = getattr(envcfg, "n_practice_generated", None) or getattr(envcfg, "n_practice")
    return [cfg.experiment.practice_seed_base + i for i in range(n)]


def freeze(env: str, cfg: Config, prereg_dir: Path = PREREG_DIR, root: Path = REPO_ROOT,
           force: bool = False) -> Path:
    if not hasattr(cfg.experiment.envs, env):
        raise PreregError(f"unknown env {env!r}")
    if getattr(cfg.experiment.envs, env).correct_threshold is None:
        raise PreregError(f"set experiment.envs.{env}.correct_threshold in config.yaml before freezing")
    out = prereg_dir / env
    if (out / "MANIFEST.sha256").exists() and not force:
        raise PreregError(f"{out} is already frozen; refusing to overwrite (use force only before any test run)")
    out.mkdir(parents=True, exist_ok=True)

    envcfg = getattr(cfg.experiment.envs, env)
    rng = secrets.SystemRandom()
    p_seeds = set(practice_seeds(cfg, env))
    t_seeds: list[int] = []
    while len(t_seeds) < envcfg.n_test:
        s = rng.randrange(1, 2**31 - 1)
        if s not in p_seeds and s not in t_seeds:
            t_seeds.append(s)

    hashes = code_hashes(env, cfg, root)
    frozen: dict[str, Any] = {
        "env": env,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "git_head_at_freeze": _git("rev-parse", "HEAD"),
        "git_dirty_at_freeze": bool(_git("status", "--porcelain")),
        "experiment": cfg.experiment.env_view(env),
        "experiment_hash": cfg.experiment.canonical_hash(env),
        "arms": cfg.experiment.arms,
        "max_tool_calls": cfg.experiment.max_tool_calls,
        "repeats": cfg.experiment.repeats,
        "practice_seeds": sorted(p_seeds),
        "n_test": envcfg.n_test,
        "analysis_plan": ANALYSIS_PLAN,
        "code_hashes": hashes,
    }
    # LF on every OS, so the committed files match what any checkout hashes
    (out / "frozen.json").write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", newline="\n")
    (out / "test_seeds.json").write_text(json.dumps({"env": env, "test_seeds": t_seeds}, indent=2) + "\n",
                                         newline="\n")
    (out / "MANIFEST.sha256").write_text(_manifest(out, hashes), newline="\n")
    return out


def _manifest(out: Path, hashes: dict[str, str]) -> str:
    lines = [f"{_sha256_text_file(out / n)}  prereg/{out.name}/{n}" for n in ("frozen.json", "test_seeds.json")]
    lines += [f"{h}  {p}" for p, h in sorted(hashes.items())]
    return "\n".join(lines) + "\n"


def verify(env: str, cfg: Config, prereg_dir: Path = PREREG_DIR, root: Path = REPO_ROOT) -> list[str]:
    """Return a list of problems. Empty list = the freeze still matches config and code."""
    out = prereg_dir / env
    manifest = out / "MANIFEST.sha256"
    if not manifest.exists():
        return [f"{env}: not frozen (no {manifest.relative_to(prereg_dir.parent)})"]
    problems: list[str] = []

    expected = {}
    for line in manifest.read_text().splitlines():
        if line.strip():
            h, p = line.split("  ", 1)
            expected[p] = h

    for n in ("frozen.json", "test_seeds.json"):
        key = f"prereg/{env}/{n}"
        f = out / n
        if not f.exists():
            problems.append(f"missing {key}")
        elif _sha256_text_file(f) != expected.get(key):
            problems.append(f"{key} was modified after freezing")

    current = code_hashes(env, cfg, root)
    frozen_code = {p: h for p, h in expected.items() if not p.startswith("prereg/")}
    for p, h in frozen_code.items():
        if p not in current:
            problems.append(f"{p} was deleted after freezing")
        elif current[p] != h:
            problems.append(f"{p} changed after freezing")
    for p in current.keys() - frozen_code.keys():
        problems.append(f"{p} was added after freezing")
    return problems


def require_frozen(env: str, cfg: Config, prereg_dir: Path = PREREG_DIR, root: Path = REPO_ROOT) -> None:
    problems = verify(env, cfg, prereg_dir, root)
    if problems:
        raise PreregError("preregistration check failed:\n  " + "\n  ".join(problems))


_RUN_TEST = (REPO_ROOT / "skillforge" / "harness" / "run_test.py").resolve()


def load_test_seeds(env: str, cfg: Config, prereg_dir: Path = PREREG_DIR, root: Path = REPO_ROOT) -> list[int]:
    """Hidden test seeds. Only callable from harness/run_test.py, and only if the freeze verifies."""
    callers = {Path(f.filename).resolve() for f in inspect.stack()[1:]}
    if _RUN_TEST not in callers:
        raise PreregError("test seeds may only be loaded by skillforge/harness/run_test.py")
    require_frozen(env, cfg, prereg_dir, root)
    data = json.loads((prereg_dir / env / "test_seeds.json").read_text())
    return list(data["test_seeds"])
