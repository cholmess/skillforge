"""Build arm B_docs' context after the forge: generic docs cut to the final skill's length.

    uv run python -m skillforge.harness.build_b_docs --env overcooked

Target = token count (student model, count_tokens) of C1's last snapshot as rendered into the
system prompt. Writes contexts/<env>/B_docs/{context.md, manifest.json}.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from skillforge import REPO_ROOT

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from skillforge.arms.b_docs import build_b_docs, write_b_docs  # noqa: E402
from skillforge.arms.context import render_skill, skill_dir  # noqa: E402
from skillforge.config import load_config  # noqa: E402
from skillforge.envs import make_env  # noqa: E402
from skillforge.llm.client import CallContext, LLMClient  # noqa: E402


async def build(env_name: str) -> None:
    cfg = load_config()
    env = make_env(env_name, cfg)
    client = LLMClient(cfg)
    k = max(cfg.experiment.skill_snapshots)
    d = skill_dir(env_name, "C1", k)
    target = await client.count_text_tokens(CallContext(role="util", arm="C1", phase="forge"),
                                            cfg.experiment.student_model, render_skill(d))
    text, n = await build_b_docs(client, cfg, env_name, target, getattr(env, "api_module", None), phase="forge")
    out = write_b_docs(env_name, text, n, target, str(d.relative_to(REPO_ROOT)))
    print(f"B_docs: {n} tokens (target {target}, from {d.name}) -> {out}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--env", required=True, choices=["overcooked", "jobshop", "forecast"])
    asyncio.run(build(ap.parse_args(argv).env))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
