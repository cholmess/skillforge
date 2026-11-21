"""Batch execution shared by run_practice and run_test: solve, then score on the eval seed.

Output layout (one directory per run):

    runs/<practice|test>/<run_id>/            (dry runs: runs/dry_run/<split>/<run_id>/)
        run.json                              run metadata (arms, contexts, counts)
        results.jsonl                         one row per (arm, snapshot, instance, repeat)
        transcripts/<label>/<instance>/r<k>.json   full conversation + dev calls + eval result
        replays/<label>/<instance>_r<k>.json  trajectory for the web app (test runs only)

Rows never contain evaluation seeds for the test split. An infrastructure failure (API error
after retries) gives `infra_error: true` and `score: null` so it can be rerun instead of being
silently scored 0; a model failure (crash, refusal, no code) is `valid: false`, `score: 0`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from skillforge import REPO_ROOT
from skillforge.arms import ArmSpec
from skillforge.config import Config
from skillforge.envs.base import Environment, EvalResult, Instance
from skillforge.harness.solve import SolveError, SolveResult, solve
from skillforge.llm.client import LLMClient, SpendLimitExceeded


@dataclass(frozen=True)
class Job:
    arm: ArmSpec
    inst: Instance
    repeat: int
    eval_seed: int


def public_seed(*parts: Any) -> int:
    """Deterministic public seed (practice evaluation, dry-run stand-ins for test seeds)."""
    h = hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16)


def run_dir(cfg: Config, split: str, run_id: str, dry_run: bool) -> Path:
    base = cfg.runs_dir / "dry_run" / split if dry_run else cfg.runs_dir / split
    return base / run_id


def git_head() -> str | None:
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or None
    except Exception:
        return None


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=str) + "\n")


async def run_jobs(
    client: LLMClient,
    env: Environment,
    jobs: list[Job],
    *,
    phase: str,
    out: Path,
    save_replays: bool,
    hide_seeds: bool,
    meta: dict[str, Any],
) -> list[dict[str, Any]]:
    cfg = client.cfg
    out.mkdir(parents=True, exist_ok=True)
    arms = {j.arm.label: j.arm for j in jobs}
    _write_json(out / "run.json", {
        **meta,
        "run_id": client.run_id,
        "env": env.name,
        "phase": phase,
        "dry_run": client.dry_run,
        "git_head": git_head(),
        "n_jobs": len(jobs),
        "arms": {k: {"model": a.model, "effort": a.effort, "snapshot": a.snapshot,
                     "context_tokens": a.context_tokens, "context_source": a.context_source,
                     "context_sha256": a.context and hashlib.sha256(a.context.encode()).hexdigest()}
                 for k, a in arms.items()},
    })
    eval_sem = asyncio.Semaphore(cfg.runtime.eval_concurrency)
    lock = asyncio.Lock()
    stop = asyncio.Event()
    rows: list[dict[str, Any]] = []

    async def one(job: Job) -> None:
        if stop.is_set():
            return
        extra = {"repeat": job.repeat}
        row: dict[str, Any] = {
            "arm": job.arm.name, "label": job.arm.label, "snapshot": job.arm.snapshot,
            "model": job.arm.model, "instance_id": job.inst.instance_id, "split": job.inst.split,
            "repeat": job.repeat, "context_tokens": job.arm.context_tokens,
        }
        if not hide_seeds:
            row["eval_seed"] = job.eval_seed
        ev: EvalResult | None = None
        try:
            res: SolveResult = await solve(client, env, job.inst, job.arm, phase=phase,
                                           eval_sem=eval_sem, extra=extra)
        except SolveError as e:
            res = e.partial
            if isinstance(e.__cause__, SpendLimitExceeded):
                stop.set()
            row.update(infra_error=True, score=None, valid=None, error=res.error)
        else:
            if res.final_code is None:
                why = "refusal" if res.refused else "no policy code produced"
                ev = EvalResult.invalid(why, res.final_source)
            else:
                async with eval_sem:
                    ev = await asyncio.to_thread(env.evaluate, res.final_code, job.inst, job.eval_seed)
            row.update(infra_error=False, score=ev.score, valid=ev.valid, error_kind=ev.error_kind)
        row.update(
            final_source=res.final_source, turns=res.turns, dev_calls=len(res.dev_calls),
            dev_scores=[d.score for d in res.dev_calls], refused=res.refused, nudged=res.nudged,
            cost_usd=res.cost_usd, **res.usage,
        )
        if ev is not None and "soups_per_episode" in ev.metrics:
            row["soups_per_episode"] = ev.metrics["soups_per_episode"]

        tdir = out / "transcripts" / job.arm.label / job.inst.instance_id
        record = res.to_json()
        record["eval"] = None if ev is None else ev.model_dump(exclude={"trajectory"})
        record["row"] = row
        _write_json(tdir / f"r{job.repeat}.json", record)
        if save_replays and ev is not None and ev.trajectory is not None:
            _write_json(out / "replays" / job.arm.label / f"{job.inst.instance_id}_r{job.repeat}.json",
                        {**ev.trajectory, "arm": job.arm.label, "repeat": job.repeat})
        async with lock:
            rows.append(row)
            with open(out / "results.jsonl", "a") as f:
                f.write(json.dumps(row, default=str) + "\n")

    await asyncio.gather(*(one(j) for j in jobs))
    if stop.is_set():
        raise SpendLimitExceeded(f"spend guard hit; partial results in {out}")
    return rows


def summarize(rows: list[dict[str, Any]]) -> str:
    by: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["label"], []).append(r)
    lines = [f"{'arm':<10} {'n':>3} {'mean':>7} {'valid':>6} {'infra':>6} {'cost_usd':>10}"]
    for label in sorted(by):
        rs = by[label]
        scored = [r["score"] for r in rs if r["score"] is not None]
        mean = sum(scored) / len(scored) if scored else float("nan")
        costs = [r["cost_usd"] for r in rs]
        cost = "n/a" if any(c is None for c in costs) else f"{sum(costs):.4f}"
        lines.append(f"{label:<10} {len(rs):>3} {mean:>7.2f} {sum(bool(r['valid']) for r in rs):>6} "
                     f"{sum(bool(r['infra_error']) for r in rs):>6} {cost:>10}")
    return "\n".join(lines)
