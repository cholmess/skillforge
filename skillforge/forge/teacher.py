"""Teacher: the teacher model solves every practice instance with the shared solve loop, so its
fundamentals come from its own experience, then writes skill v1 as teaching material for a
weaker model (not as a solution). v1 must pass validation.

The teacher's solves are a separate role ("teacher") from arm D's cold competitor: separate
conversations, separate ledger role, and they only ever see practice instances. Its working
practice policies are used internally to check validators.py; they never enter a package.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from skillforge.arms import ArmSpec
from skillforge.config import Config
from skillforge.envs.base import Environment, Instance
from skillforge.forge.author import PACKAGE_FORMAT, AuthorResult, author
from skillforge.forge.skill import (DEFAULT_POLICY_METHODS, MAX_SNIPPETS, V1_SECTIONS, rendered,
                                    validate)
from skillforge.forge.traces import digest, load_round, teacher_policies
from skillforge.harness.run_practice import run_practice
from skillforge.llm.client import CallContext, LLMClient


def teacher_spec(cfg: Config) -> ArmSpec:
    ex = cfg.experiment
    return ArmSpec("teacher", ex.teacher_model, "teacher", ex.effort.teacher, None)


def package_format(env: Environment, cfg: Config) -> str:
    fc = cfg.experiment.forge
    methods = tuple(getattr(env, "policy_methods", DEFAULT_POLICY_METHODS))
    return PACKAGE_FORMAT.format(
        max_tokens=fc.skill_max_tokens, max_snippets=MAX_SNIPPETS, snippet_max_lines=fc.snippet_max_lines,
        max_code_lines=fc.package_max_code_lines, methods=" or ".join(f"`{m}()`" for m in methods))


def author_system(env: Environment, cfg: Config, role_intro: str) -> str:
    inst0 = env.practice_instances()[0]
    return "\n".join([
        role_intro,
        "",
        package_format(env, cfg),
        "## The task, as solvers see it (one practice instance shown)",
        env.task_spec(inst0),
        "",
        "## Environment API (what policies may use)",
        env.api_docs().strip(),
    ]) + "\n"


TEACHER_INTRO = (
    "You are the teacher. You solved a set of practice instances yourself; your traces are "
    "below. Now write skill v1: a short course that teaches a smaller, weaker model to write its "
    "own good policies for new maps of the same kind. Do not hand it a solution. Give it the "
    "fundamentals from your own experience: your mental model of the task, the key concepts, "
    "decision principles that generalize to unseen layouts, the typical mistakes (yours "
    "included) with how to detect and avoid them, and what to verify with run_dev. The student "
    "will practice with this package and a mentor will add tips from its mistakes afterwards.\n\n"
    "Your own policies below are for your reference only. Never copy or reconstruct them in the "
    "package: no class Policy and no complete policy in any form; at most a few short snippets "
    "(one helper or one check each)."
)


def make_validate_fn(client: LLMClient, env: Environment, cfg: Config, workdir: Path,
                     eval_sem: asyncio.Semaphore, label: str, *,
                     teacher_policies: list[tuple[Instance, str]] | None = None,
                     required_sections: tuple[str, ...] = V1_SECTIONS, extra_check=None):
    """validate_fn for author(): token count + skill.validate (+ optional extra gate).

    `teacher_policies` stay in memory: only instance ids reach the validation report."""

    async def fn(files: dict[str, str], attempt: int) -> tuple[bool, str | None, dict[str, Any]]:
        text = rendered(files, workdir / f"{label}_a{attempt}")
        n = await client.count_text_tokens(CallContext(role="util", phase="forge", extra={"label": label}),
                                           cfg.experiment.student_model, text)
        rep = await validate(files, env, cfg, token_count=n, eval_sem=eval_sem,
                             teacher_policies=teacher_policies, required_sections=required_sections)
        info: dict[str, Any] = {"validation": rep.to_json()}
        if not rep.ok:
            return False, rep.feedback(), info
        if extra_check is not None:
            ok, fb, more = await extra_check(files, attempt, workdir / f"{label}_a{attempt}")
            info.update(more)
            return ok, fb, info
        return True, None, info

    return fn


def validation_policies(env: Environment, cfg: Config, teacher_run: str, dry_run: bool) -> list[tuple[Instance, str]]:
    """The teacher's valid final policies on the validation instances (any valid ones if none
    of those is valid), each paired with the practice instance it was written for."""
    by_id = teacher_policies(Path(teacher_run), cfg, dry_run)
    insts = env.practice_instances()
    chosen = [insts[i] for i in cfg.experiment.forge.validation_instances[env.name] if insts[i].instance_id in by_id]
    if not chosen:
        chosen = [i for i in insts if i.instance_id in by_id][:3]
    return [(i, by_id[i.instance_id]) for i in chosen]


async def teach(cfg: Config, env: Environment, client: LLMClient, *, dry_run: bool, workdir: Path,
                eval_sem: asyncio.Semaphore) -> tuple[AuthorResult, str, list[tuple[Instance, str]]]:
    """Returns the author result for v1, the practice run directory of the teacher's solves and
    the teacher policies used to check validators.py (in memory only)."""
    # Bounded: only the configured subset (forge.teacher_instances), else every practice instance.
    t_idx = cfg.experiment.forge.teacher_instances.get(env.name)
    _, run_path = await run_practice(cfg, env.name, [], instances=t_idx, repeats=1, dry_run=dry_run,
                                     env=env, client=client, specs=[teacher_spec(cfg)], out_name="teacher")
    records = load_round(Path(run_path), cfg, dry_run)
    tpols = validation_policies(env, cfg, run_path, dry_run)
    first_user = (
        f"Your practice traces ({len(records)} instances):\n\n{digest(records)}\n\n"
        "Write skill v1 now as tagged files: SKILL.md with the sections Mental model, Key concepts, "
        "Decision principles, Common mistakes and Self-check; optionally validators.py and a few "
        "short snippets. No complete policy anywhere."
    )
    ex = cfg.experiment
    res = await author(
        client, CallContext(role="teacher", phase="forge", run_id=client.run_id, extra={"version": 1}),
        model=ex.teacher_model, effort=ex.effort.teacher,
        system=author_system(env, cfg, TEACHER_INTRO), first_user=first_user,
        validate_fn=make_validate_fn(client, env, cfg, workdir, eval_sem, "v1", teacher_policies=tpols),
        max_attempts=ex.forge.max_attempts,
    )
    return res, run_path, tpols
