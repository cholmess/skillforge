"""Setup shared by run_practice and run_test."""

from __future__ import annotations

import dataclasses

from skillforge.arms import ArmSpec
from skillforge.arms.b_docs import build_b_docs
from pathlib import Path

from skillforge.arms.context import CONTEXTS_DIR, build_arms
from skillforge.config import Config
from skillforge.envs.base import Environment
from skillforge.harness.dry_run import mock_transport
from skillforge.llm.client import CallContext, LLMClient

# Dry runs have no skill to match, so B_docs is cut to this many (estimated) tokens instead.
DRY_RUN_B_DOCS_TOKENS = 2000


def make_client(cfg: Config, env: Environment, dry_run: bool) -> LLMClient:
    if dry_run:
        code = getattr(env, "dry_run_policy_code", None)
        if code is None:
            raise RuntimeError(f"env {env.name} has no dry_run_policy_code()")
        # Separate ledger: dry-run records never mix with the real spend ledger.
        return LLMClient(cfg, transport=mock_transport(code()), dry_run=True,
                         ledger_path=cfg.runs_dir / "dry_run" / "calls.jsonl")
    return LLMClient(cfg)  # raises PricingMissing until prices are filled in


async def resolve_arms(client: LLMClient, cfg: Config, env: Environment, arms: list[str],
                       *, dry_run: bool, phase: str, snapshots: list[int] | None = None,
                       contexts_root: Path = CONTEXTS_DIR) -> list[ArmSpec]:
    specs = build_arms(cfg, env.name, arms, dry_run=dry_run, snapshots=snapshots, root=contexts_root)
    out = []
    for s in specs:
        if s.name == "B_docs" and s.context_source == "pending":  # dry run only
            text, n = await build_b_docs(client, cfg, env.name, DRY_RUN_B_DOCS_TOKENS,
                                         getattr(env, "api_module", None), phase=phase)
            s = dataclasses.replace(s, context=text, context_tokens=n,
                                    context_source=f"dry-run, cut to {DRY_RUN_B_DOCS_TOKENS} tokens")
        elif s.context is not None and s.context_tokens is None:
            n = await client.count_text_tokens(CallContext(role="util", arm=s.name, phase=phase),
                                               cfg.experiment.student_model, s.context)
            s = dataclasses.replace(s, context_tokens=n)
        out.append(s)
    return out
