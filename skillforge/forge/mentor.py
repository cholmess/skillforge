"""Mentor: the teacher model diagnoses the student's mistakes in one practice round of
Haiku + v_k and writes v_k+1 with corrective tips. It never writes a solution.

Round k:
  1. Haiku + v_k (arm C1) and Haiku + v1 (arm C0, never rewritten) solve the fixed round subset
     of practice instances, `forge.round_repeats` times each. C0's rounds exist so both arms get
     the same practice; only C1's traces go to the mentor (C0's mean scores are shown as a noise
     reference). Haiku + v_k also solves the held-out practice instances
     (`forge.holdout_instances`); the mentor never sees those traces or their names.
  2. The mentor sees v_k, a score table (means and every repeat), the lowest- and highest-scoring
     C1 trace per round instance (read through forge.traces: practice outputs only, enforced in
     code) and the history of earlier rounds: what each version changed, which tips it added and
     what the gate measured. It writes v_k+1, a change log and a <new_tips> list (at most
     `forge.max_new_tips`).
  3. v_k+1 must pass skill validation and the gate. Haiku + candidate solves every round and
     held-out instance `gate_repeats` times. It fails if, on any instance, its mean falls below
     v_k's mean by more than `max_regression_frac` (or below correct_threshold where v_k's mean
     was above it), or, with `require_improvement`, if the mean improvement over all gate
     instances is not above `min_improvement` with bootstrap probability >= improvement_confidence.
     Failures go back to the mentor as feedback (held-out maps only in aggregate).
  4. If every attempt fails, v_k+1 is a copy of v_k, marked "carried forward".
"""

from __future__ import annotations

import json
import random
import asyncio
from pathlib import Path
from statistics import fmean
from typing import Any

from skillforge.arms import ArmSpec
from skillforge.arms.context import skill_context, skill_dir
from skillforge.config import Config
from skillforge.envs.base import Environment, Instance
from skillforge.forge.author import AuthorResult, author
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
    "behavior, phrased so it generalizes beyond the specific map, and ends with the version "
    "that introduced it, e.g. `(v3)`. You may also edit the earlier sections where they misled "
    "the student; keep what worked.\n\n"
    "How your version is judged: the student solves every practice map several times with it, "
    "including maps you never see. It is accepted only if its mean score is higher than the "
    "current version's and it does not lose ground on any map. The student's score on one map "
    "varies a lot from one solve to the next, so a difference you see on a single solve, or "
    "one within the spread of the repeats, is noise, not a mistake to fix. Fix mistakes that "
    "recur across solves or maps. Change at most a few tips per version and list them in "
    "<new_tips>, so their effect can be measured. Use the history: drop or rework tips from "
    "versions that did not improve the score, and do not repeat a change that was rejected. "
    "Advice you have not seen work is a guess: say so in the change log, and prefer a smaller, "
    "measurable change over a large rewrite. Keep the package short: the student has only a "
    "few dev runs, so do not prescribe a workflow that needs more.\n\n"
    "Do not write the student's policy for it: no class Policy and no complete policy in any "
    "form, not in SKILL.md, snippets or validators.py; at most a few short snippets."
)


def student_spec(cfg: Config, arm: str, version: int, d: Path, label_suffix: str = "") -> ArmSpec:
    ex = cfg.experiment
    text, validators = skill_context(d)
    return ArmSpec(arm, ex.student_model, "student", ex.effort.student, text, snapshot=version,
                   context_source=str(d) + label_suffix, validators=validators)


def solved(rows: list[dict[str, Any]], threshold: float) -> dict[str, float]:
    """C1 instances whose MEAN score over repeats reaches the threshold (C0 rows never count)."""
    return {i: m for i, m in mean_scores(scores_by_instance(rows, "C1")).items() if m >= threshold}


def scores_by_instance(rows: list[dict[str, Any]], label_prefix: str | None = None) -> dict[str, list[float]]:
    """instance_id -> scores of every repeat (infrastructure errors, score None, are left out)."""
    out: dict[str, list[float]] = {}
    for r in rows:
        if label_prefix is not None and not r["label"].startswith(label_prefix):
            continue
        if r["score"] is not None:
            out.setdefault(r["instance_id"], []).append(float(r["score"]))
    return out


def mean_scores(by_inst: dict[str, list[float]]) -> dict[str, float]:
    return {i: fmean(s) for i, s in by_inst.items() if s}


def improvement_test(base: dict[str, list[float]], cand: dict[str, list[float]], *, min_improvement: float,
                     resamples: int, seed: int = 0) -> tuple[float, float]:
    """Mean over shared instances of (candidate mean - baseline mean), and the bootstrap
    probability that it exceeds `min_improvement` (repeats resampled within each instance and
    arm). Returns (nan, 0.0) when no instance has scores in both arms."""
    insts = [i for i in base if base[i] and cand.get(i)]
    if not insts:
        return float("nan"), 0.0
    diff = fmean(fmean(cand[i]) - fmean(base[i]) for i in insts)
    rng = random.Random(seed)
    wins = 0
    for _ in range(resamples):
        d = fmean(fmean(rng.choices(cand[i], k=len(cand[i]))) - fmean(rng.choices(base[i], k=len(base[i])))
                  for i in insts)
        wins += d > min_improvement
    return diff, wins / resamples


def check_gate(base: dict[str, list[float]], cand: dict[str, list[float]], *, threshold: float,
               max_regression_frac: float, require_improvement: bool, min_improvement: float,
               confidence: float, resamples: int, hidden: set[str] = frozenset(), version: int = 0,
               ) -> tuple[bool, str | None, dict[str, Any]]:
    """The gate decision, without running anything. `hidden` instances (held out from the
    mentor) appear in the feedback only in aggregate."""
    bm, cm = mean_scores(base), mean_scores(cand)

    def fmt(x: float | None) -> str:
        return "n/a" if x is None else f"{x:.2f}"

    regress = []
    for i, b in bm.items():
        c = cm.get(i)
        lost = c is None or c < b * (1 - max_regression_frac) or (b >= threshold and c < threshold)
        if lost:
            regress.append(i)
    diff, p_better = improvement_test(base, cand, min_improvement=min_improvement, resamples=resamples)
    improved = p_better >= confidence
    info = {"baseline": bm, "candidate": cm, "baseline_runs": base, "candidate_runs": cand,
            "regressed": regress, "mean_improvement": diff, "p_improvement": p_better,
            "improvement_required": require_improvement}
    lines: list[str] = []
    shown = [i for i in regress if i not in hidden]
    if shown:
        lines.append(f"Regression gate failed: with your new package the student loses ground on maps it handled "
                     f"with v{version} (mean over repeats; the limit is a {max_regression_frac:.0%} drop, or "
                     f"falling below the threshold {threshold}):")
        lines += [f"- {i}: v{version} mean {fmt(bm[i])} {base[i]}, new version mean {fmt(cm.get(i))} "
                  f"{cand.get(i, [])}" for i in shown]
    n_hidden = len([i for i in regress if i in hidden])
    if n_hidden:
        lines.append(f"Regression on held-out maps: the new version loses ground on {n_hidden} of "
                     f"{len([i for i in bm if i in hidden])} maps you do not see. Tips that only fit the "
                     "practice maps you see are the likely cause.")
    if require_improvement and not improved:
        lines.append(f"No measurable improvement: mean change over all gate maps {fmt(diff)} (needs > "
                     f"{min_improvement}), probability it is a real gain {p_better:.2f} (needs >= {confidence}). "
                     "A version must raise the student's score, not just keep it.")
    ok = not regress and (improved or not require_improvement)
    return ok, (None if ok else "\n".join(lines)), info


def pick_traces(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per instance, the lowest- and the highest-scoring repeat (one record if they coincide)."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by.setdefault(r["row"]["instance_id"], []).append(r)

    def key(r: dict[str, Any]) -> float:
        s = r["row"].get("score")
        return float("inf") if s is None else s

    out = []
    for inst in sorted(by):
        rs = sorted(by[inst], key=key)
        out += [rs[0]] if len(rs) == 1 or rs[0] is rs[-1] else [rs[0], rs[-1]]
    return out


def score_table(c1: dict[str, list[float]], c0: dict[str, list[float]], k: int, hidden_mean: float | None) -> str:
    def fmt(xs: list[float]) -> str:
        return f"{fmean(xs):.2f} ({', '.join(f'{x:.2f}' for x in xs)})" if xs else "n/a"

    lines = [f"| Map | Student with v{k}: mean (each solve) | Student with v1, never rewritten: mean (each solve) |",
             "|---|---|---|"]
    for i in sorted(set(c1) | set(c0)):
        lines.append(f"| {i} | {fmt(c1.get(i, []))} | {fmt(c0.get(i, []))} |")
    if hidden_mean is not None:
        lines.append(f"\nHeld-out maps (not shown to you): student with v{k} mean {hidden_mean:.2f}.")
    lines.append("\nThe v1 column uses the same course every round, so its spread shows how much scores vary by "
                 "chance alone.")
    return "\n".join(lines)


def history_text(history: list[dict[str, Any]]) -> str:
    """What earlier rounds tried and what the gate measured; held-out maps only in aggregate."""
    if not history:
        return "No earlier rounds."
    out = []
    for h in history:
        v = h["version"]
        head = f"### Round {v - 1}: v{v - 1} -> v{v}, " + ("accepted" if h.get("accepted") else
                                                            "rejected, carried forward unchanged")
        lines = [head]
        if h.get("round_means"):
            lines.append("Round means (v{} / v1): ".format(v - 1) + "; ".join(
                f"{i} {m['C1']:.2f} / {m['C0']:.2f}" if m.get("C0") is not None else f"{i} {m['C1']:.2f}"
                for i, m in sorted(h["round_means"].items()) if m.get("C1") is not None))
        for a in h.get("attempt_summaries", []):
            lines.append(f"- attempt {a['n']}: {'accepted' if a['ok'] else 'rejected'}"
                         + (f"; tips tried: {a['new_tips']}" if a.get("new_tips") else "")
                         + (f"; mean change {a['mean_improvement']:+.2f}, P(gain) {a['p_improvement']:.2f}"
                            if a.get("mean_improvement") is not None else "")
                         + (f"; reason: {a['reason']}" if a.get("reason") else ""))
        if h.get("change_log"):
            lines.append(f"Change log of v{v}: {h['change_log'][:1500]}")
        out.append("\n".join(lines))
    return "\n\n".join(out)


def _attempt_summary(a: Any) -> dict[str, Any]:
    g = (a.info or {}).get("gate") or {}
    reason = None if a.ok else (a.feedback or "").split("\n")[0][:300]
    mi = g.get("mean_improvement")
    return {"n": a.n, "ok": a.ok, "new_tips": (a.info or {}).get("new_tips"), "reason": reason,
            "mean_improvement": None if mi is None or mi != mi else mi, "p_improvement": g.get("p_improvement")}


async def mentor_round(cfg: Config, env: Environment, client: LLMClient, k: int, *, contexts_root: Path,
                       dry_run: bool, threshold: float, workdir: Path,
                       eval_sem: asyncio.Semaphore,
                       teacher_policies: list[tuple[Instance, str]] | None = None,
                       history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """`teacher_policies` (in memory only) check the candidate's validators.py. `history` is the
    list of earlier rounds' "summary" entries, shown to the mentor."""
    ex = cfg.experiment
    fc = ex.forge
    round_idx = fc.round_instances[env.name]
    hold_idx = list(fc.holdout_instances.get(env.name) or [])
    all_insts = env.practice_instances()
    hidden = {all_insts[i].instance_id for i in hold_idx}
    gate_reps = fc.gate_repeats or fc.round_repeats
    vk = skill_dir(env.name, "C1", k, contexts_root)
    c0 = skill_dir(env.name, "C0", 1, contexts_root)

    rows, run_path = await run_practice(
        cfg, env.name, [], instances=round_idx, repeats=fc.round_repeats, dry_run=dry_run, env=env,
        client=client, specs=[student_spec(cfg, "C1", k, vk), student_spec(cfg, "C0", 1, c0)], out_name=f"round{k}")
    hold_rows: list[dict[str, Any]] = []
    hold_path = None
    if hold_idx:
        hold_rows, hold_path = await run_practice(
            cfg, env.name, [], instances=hold_idx, repeats=fc.round_repeats, dry_run=dry_run, env=env,
            client=client, specs=[student_spec(cfg, "C1", k, vk)], out_name=f"round{k}_holdout")
    c1_runs = scores_by_instance(rows, "C1")
    c0_runs = scores_by_instance(rows, "C0")
    hold_runs = scores_by_instance(hold_rows, "C1")
    base = {**c1_runs, **hold_runs}
    base_solved = {i: m for i, m in mean_scores(base).items() if m >= threshold}  # kept for the record

    async def gate(files: dict[str, str], attempt: int, cand_dir: Path) -> tuple[bool, str | None, dict[str, Any]]:
        spec = student_spec(cfg, "C1", k + 1, cand_dir, label_suffix=" (candidate)")
        cand_rows, cand_path = await run_practice(
            cfg, env.name, [], instances=round_idx + hold_idx, repeats=gate_reps, dry_run=dry_run, env=env,
            client=client, specs=[spec], out_name=f"round{k}_gate{attempt}")
        ok, fb, g = check_gate(base, scores_by_instance(cand_rows), threshold=threshold,
                               max_regression_frac=fc.max_regression_frac,
                               require_improvement=fc.require_improvement, min_improvement=fc.min_improvement,
                               confidence=fc.improvement_confidence, resamples=fc.bootstrap_resamples,
                               hidden=hidden, version=k)
        return ok, fb, {"gate": {"run": cand_path, "base_solved": base_solved, **g}}

    records = load_round(Path(run_path), cfg, dry_run, labels={f"C1@v{k}"})
    shown = pick_traces(records)
    hidden_mean = fmean(mean_scores(hold_runs).values()) if hold_runs else None
    first_user = (
        f"## Current skill package (v{k})\n\n{format_files(read_files(vk))}\n\n"
        f"## History of earlier rounds\n\n{history_text(history or [])}\n\n"
        f"## Practice round {k}: scores ({fc.round_repeats} solve(s) per map)\n\n"
        f"{score_table(c1_runs, c0_runs, k, hidden_mean)}\n\n"
        f"## Practice round {k}: the student's traces with v{k} (lowest- and highest-scoring solve per map, "
        f"{len(shown)} traces)\n\n{digest(shown)}\n\n"
        f"Diagnose the student's recurring mistakes, then write v{k + 1} as tagged files, complete (not a "
        "diff): SKILL.md keeps the sections Mental model, Key concepts, Decision principles, "
        "Common mistakes and Self-check, and adds or revises `## Tips` (observed mistake, why, "
        "corrected behavior, version tag). No complete policy anywhere. Then write "
        "<change_log>what you changed and why, and which changes are untested guesses</change_log> and "
        "<new_tips>one line per new or changed tip"
        + (f", at most {fc.max_new_tips}" if fc.max_new_tips is not None else "") + "</new_tips>."
    )
    validate = make_validate_fn(client, env, cfg, workdir, eval_sem, f"v{k + 1}",
                                teacher_policies=teacher_policies,
                                required_sections=(*V1_SECTIONS, TIPS_SECTION), extra_check=gate)
    res: AuthorResult = await author(
        client, CallContext(role="mentor", phase="forge", run_id=client.run_id, extra={"version": k + 1}),
        model=ex.teacher_model, effort=ex.effort.mentor,
        system=author_system(env, cfg, MENTOR_INTRO), first_user=first_user,
        validate_fn=validate, max_attempts=fc.max_attempts,
        max_new_tips=fc.max_new_tips, require_new_tips=True,
    )

    dst = skill_dir(env.name, "C1", k + 1, contexts_root)
    attempts = [a.__dict__ for a in res.attempts]
    if res.files is not None:
        last = res.attempts[-1].info
        write_package(dst, res.files, {
            "version": k + 1, "parent": k, "token_count": last["validation"]["token_count"],
            "change_log": res.change_log, "new_tips": res.new_tips, "carried_forward": False,
            "practice_round": run_path, "holdout_round": hold_path,
            "validation": last["validation"], "gate": last.get("gate"),
        })
    else:
        man = json.loads((vk / "manifest.json").read_text())
        write_package(dst, read_files(vk), {
            **man, "version": k + 1, "parent": k, "carried_forward": True, "practice_round": run_path,
            "holdout_round": hold_path,
            "change_log": f"carried forward from v{k}: mentor produced no accepted package "
                          f"in {len(res.attempts)} attempt(s){' (refusal)' if res.refused else ''}",
        })
    c1m, c0m = mean_scores(c1_runs), mean_scores(c0_runs)
    summary = {
        "version": k + 1, "accepted": res.files is not None,
        "change_log": res.change_log if res.files is not None else None,
        "round_means": {i: {"C1": c1m.get(i), "C0": c0m.get(i)} for i in sorted(set(c1m) | set(c0m))},
        "holdout_mean": hidden_mean,
        "attempt_summaries": [_attempt_summary(a) for a in res.attempts],
    }
    return {"version": k + 1, "round_run": run_path, "holdout_run": hold_path, "accepted": res.files is not None,
            "refused": res.refused, "attempts": attempts,
            "round_scores": {lab: mean_scores(scores_by_instance([r for r in rows if r["label"] == lab]))
                             for lab in sorted({r["label"] for r in rows})},
            "round_runs": {"C1": c1_runs, "C0": c0_runs, "C1_holdout": hold_runs},
            "summary": summary}
