"""Teacher: Fable solves every practice instance with the shared solve loop, then compiles
skill v1 from its own traces (what worked, what failed and why). v1 must pass validation.

The teacher's solves are a separate role ("teacher") from arm D's cold competitor: separate
conversations, separate ledger role, and they only ever see practice instances.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from skillforge.arms import ArmSpec
from skillforge.config import Config
from skillforge.envs.base import Environment
from skillforge.forge.author import PACKAGE_FORMAT, AuthorResult, author
from skillforge.forge.skill import rendered, validate
from skillforge.forge.traces import digest, load_round
from skillforge.harness.run_practice import run_practice
from skillforge.llm.client import CallContext, LLMClient


def teacher_spec(cfg: Config) -> ArmSpec:
    ex = cfg.experiment
    return ArmSpec("teacher", ex.teacher_model, "teacher", ex.effort.teacher, None)


def author_system(env: Environment, cfg: Config, role_intro: str) -> str:
    inst0 = env.practice_instances()[0]
    return "\n".join([
        role_intro,
        "",
        PACKAGE_FORMAT.format(max_tokens=cfg.experiment.forge.skill_max_tokens),
        "## The task, as solvers see it (one practice instance shown)",
        env.task_spec(inst0),
        "",
        "## Environment API (what policies may use)",
        env.api_docs().strip(),
    ]) + "\n"


TEACHER_INTRO = (
    "You are the teacher. You solved a set of practice instances yourself; your traces are "
    "below. Now write skill v1: a compact package that lets a smaller model write strong "
    "policies for new maps of the same kind. Distill which strategies worked, which failed and "
    "why, into decision procedures, failure modes, validators and worked examples."
)


def make_validate_fn(client: LLMClient, env: Environment, cfg: Config, workdir: Path,
                     eval_sem: asyncio.Semaphore, label: str, extra_check=None):
    """validate_fn for author(): token count + skill.validate (+ optional extra gate)."""
    fc = cfg.experiment.forge
    insts = env.practice_instances()
    vinsts = [insts[i] for i in fc.validation_instances[env.name]]

    async def fn(files: dict[str, str], attempt: int) -> tuple[bool, str | None, dict[str, Any]]:
        text = rendered(files, workdir / f"{label}_a{attempt}")
        n = await client.count_text_tokens(CallContext(role="util", phase="forge", extra={"label": label}),
                                           cfg.experiment.student_model, text)
        rep = await validate(files, env, vinsts, cfg, token_count=n, eval_sem=eval_sem)
        info: dict[str, Any] = {"validation": rep.to_json()}
        if not rep.ok:
            return False, rep.feedback(), info
        if extra_check is not None:
            ok, fb, more = await extra_check(files, attempt, workdir / f"{label}_a{attempt}")
            info.update(more)
            return ok, fb, info
        return True, None, info

    return fn


async def teach(cfg: Config, env: Environment, client: LLMClient, *, dry_run: bool, workdir: Path,
                eval_sem: asyncio.Semaphore) -> tuple[AuthorResult, str]:
    """Returns the author result for v1 and the practice run directory of the teacher's solves."""
    _, run_path = await run_practice(cfg, env.name, [], instances=None, repeats=1, dry_run=dry_run,
                                     env=env, client=client, specs=[teacher_spec(cfg)], out_name="teacher")
    records = load_round(Path(run_path), cfg, dry_run)
    first_user = (
        f"Your practice traces ({len(records)} instances):\n\n{digest(records)}\n\n"
        "Write skill v1 now as tagged files."
    )
    ex = cfg.experiment
    res = await author(
        client, CallContext(role="teacher", phase="forge", run_id=client.run_id, extra={"version": 1}),
        model=ex.teacher_model, effort=ex.effort.teacher,
        system=author_system(env, cfg, TEACHER_INTRO), first_user=first_user,
        validate_fn=make_validate_fn(client, env, cfg, workdir, eval_sem, "v1"),
        max_attempts=ex.forge.max_attempts,
    )
    return res, run_path
