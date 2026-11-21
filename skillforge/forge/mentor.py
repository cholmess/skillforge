"""Mentor: the teacher model diagnoses the student's mistakes in ONE practice round of
Haiku + v_k and writes v_k+1 with corrective tips. It never writes a solution.

Round k:
  1. Haiku + v_k (arm C1) and Haiku + v1 (arm C0, never rewritten) solve the fixed round subset
     of practice instances. C0's rounds exist so both arms get the same practice; only C1's
     traces go to the mentor.
  2. The mentor sees v_k and that round's C1 traces, read through forge.traces (practice
     outputs only, enforced in code), diagnoses the student's actual mistakes and writes v_k+1
     (a Tips section, plus edits to earlier sections if needed) and a change log.
  3. v_k+1 must pass skill validation and the regression gate: on every round instance that v_k
     solved (score >= correct_threshold), Haiku + candidate must also reach the threshold
     (baseline vs candidate). Failures go back to the mentor as feedback.
  4. If every attempt fails, v_k+1 is a copy of v_k, marked "carried forward".
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from skillforge.arms import ArmSpec
from skillforge.arms.context import skill_context, skill_dir
from skillforge.config import Config
from skillforge.envs.base import Environment
from skillforge.forge.author import AuthorResult, author
from skillforge.envs.base import Instance
from skillforge.forge.skill import TIPS_SECTION, V1_SECTIONS, format_files, read_files, write_package
from skillforge.forge.teacher import author_system, make_validate_fn
from skillforge.forge.traces import digest, load_round
from skillforge.harness.run_practice import run_practice
from skillforge.llm.client import CallContext, LLMClient

MENTOR_INTRO = (
    "You are the mentor. A smaller student model studied the current skill package (a short "
    "course, not a solution), then wrote its own policies for a round of practice maps; its "
    "traces are below. Your job is to diagnose the student's actual mistakes and teach it to "
    "avoid them. Add or revise the `## Tips` section of SKILL.md. Each tip states (1) the "
    "mistake you observed in the student's traces, (2) why it happened, and (3) the corrected "
    "behavior, phrased so it generalizes beyond the specific map. You may also edit the earlier "
    "sections where they misled the student; keep what worked. The new version must not do "
    "worse on the instances the student already solved.\n\n"
    "Do not write the student's policy for it: no class Policy and no complete policy in any "
    "form, not in SKILL.md, snippets or validators.py; at most a few short snippets."
)


def student_spec(cfg: Config, arm: str, version: int, d: Path, label_suffix: str = "") -> ArmSpec:
    ex = cfg.experiment
    text, validators = skill_context(d)
    return ArmSpec(arm, ex.student_model, "student", ex.effort.student, text, snapshot=version,
                   context_source=str(d) + label_suffix, validators=validators)


def solved(rows: list[dict[str, Any]], threshold: float) -> dict[str, float]:
    return {r["instance_id"]: r["score"] for r in rows
            if r["label"].startswith("C1") and r["score"] is not None and r["score"] >= threshold}


async def mentor_round(cfg: Config, env: Environment, client: LLMClient, k: int, *, contexts_root: Path,
                       dry_run: bool, threshold: float, workdir: Path,
                       eval_sem: asyncio.Semaphore,
                       teacher_policies: list[tuple[Instance, str]] | None = None) -> dict[str, Any]:
    """`teacher_policies` (in memory only) check the candidate's validators.py."""
    ex = cfg.experiment
    fc = ex.forge
    round_idx = fc.round_instances[env.name]
    all_insts = env.practice_instances()
    vk = skill_dir(env.name, "C1", k, contexts_root)
    c0 = skill_dir(env.name, "C0", 1, contexts_root)

    rows, run_path = await run_practice(
        cfg, env.name, [], instances=round_idx, repeats=1, dry_run=dry_run, env=env, client=client,
        specs=[student_spec(cfg, "C1", k, vk), student_spec(cfg, "C0", 1, c0)], out_name=f"round{k}")
    base_solved = solved(rows, threshold)

    async def gate(files: dict[str, str], attempt: int, cand_dir: Path) -> tuple[bool, str | None, dict[str, Any]]:
        if not base_solved:
            return True, None, {"gate": {"checked": [], "note": "v_k solved no round instance"}}
        idx = [i for i in round_idx if all_insts[i].instance_id in base_solved]
        spec = student_spec(cfg, "C1", k + 1, cand_dir, label_suffix=" (candidate)")
        cand_rows, cand_path = await run_practice(
            cfg, env.name, [], instances=idx, repeats=1, dry_run=dry_run, env=env, client=client,
            specs=[spec], out_name=f"round{k}_gate{attempt}")
        fails = [r for r in cand_rows if r["score"] is None or r["score"] < threshold]
        info = {"gate": {"run": cand_path, "baseline": base_solved,
                         "candidate": {r["instance_id"]: r["score"] for r in cand_rows}}}
        if not fails:
            return True, None, info
        def fmt(x: float | None) -> str:
            return "n/a" if x is None else f"{x:.2f}"

        lines = [f"- {r['instance_id']}: v{k} scored {fmt(base_solved[r['instance_id']])}, the new version "
                 f"scored {fmt(r['score'])} (threshold {threshold}); "
                 f"{r.get('error_kind') or r['final_source']}" for r in fails]
        fb = ("Regression gate failed: with your new package the student no longer solves instances "
              f"it solved with v{k}:\n" + "\n".join(lines))
        return False, fb, info

    records = load_round(Path(run_path), cfg, dry_run, labels={f"C1@v{k}"})
    first_user = (
        f"## Current skill package (v{k})\n\n{format_files(read_files(vk))}\n\n"
        f"## Practice round {k}: the student's traces with v{k} ({len(records)} instances)\n\n"
        f"{digest(records)}\n\n"
        f"Diagnose the student's mistakes, then write v{k + 1} as tagged files, complete (not a "
        "diff): SKILL.md keeps the sections Mental model, Key concepts, Decision principles, "
        "Common mistakes and Self-check, and adds or revises `## Tips` (observed mistake, why, "
        "corrected behavior). No complete policy anywhere. Then write "
        "<change_log>what you changed and why</change_log>."
    )
    res: AuthorResult = await author(
        client, CallContext(role="mentor", phase="forge", run_id=client.run_id, extra={"version": k + 1}),
        model=ex.teacher_model, effort=ex.effort.mentor,
        system=author_system(env, cfg, MENTOR_INTRO), first_user=first_user,
        validate_fn=make_validate_fn(client, env, cfg, workdir, eval_sem, f"v{k + 1}",
                                     teacher_policies=teacher_policies,
                                     required_sections=(*V1_SECTIONS, TIPS_SECTION), extra_check=gate),
        max_attempts=fc.max_attempts,
    )

    dst = skill_dir(env.name, "C1", k + 1, contexts_root)
    attempts = [a.__dict__ for a in res.attempts]
    if res.files is not None:
        last = res.attempts[-1].info
        write_package(dst, res.files, {
            "version": k + 1, "parent": k, "token_count": last["validation"]["token_count"],
            "change_log": res.change_log, "carried_forward": False, "practice_round": run_path,
            "validation": last["validation"], "gate": last.get("gate"),
        })
    else:
        man = json.loads((vk / "manifest.json").read_text())
        write_package(dst, read_files(vk), {
            **man, "version": k + 1, "parent": k, "carried_forward": True, "practice_round": run_path,
            "change_log": f"carried forward from v{k}: mentor produced no accepted package "
                          f"in {len(res.attempts)} attempt(s){' (refusal)' if res.refused else ''}",
        })
    return {"version": k + 1, "round_run": run_path, "accepted": res.files is not None,
            "refused": res.refused, "attempts": attempts,
            "round_scores": _scores(rows)}


def _scores(rows: list[dict[str, Any]]) -> dict[str, dict[str, float | None]]:
    out: dict[str, dict[str, float | None]] = {}
    for r in rows:
        out.setdefault(r["label"], {})[r["instance_id"]] = r["score"]
    return out
