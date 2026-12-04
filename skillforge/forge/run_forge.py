"""Run the forge: teacher -> skill v1 -> mentor rounds -> v2..v(n+1), then build B_docs
(only when B_docs is one of the configured arms).

    uv run python -m skillforge.forge.run_forge --env overcooked --dry-run
    uv run python -m skillforge.forge.run_forge --env overcooked

A real run refuses unless prereg/<env> is frozen and verifies (teaching happens only after
preregistration), prices and correct_threshold are set, and contexts/<env>/ does not exist
yet. It writes contexts/<env>/{C0/v1, C1/v1..v(n+1), B_docs, forge.json}; all model calls go to
runs/calls.jsonl with roles teacher / mentor / student, so the one-time cost is auditable.

A dry run uses the mock model and writes contexts to runs/dry_run/contexts/<run_id>/, never
to contexts/.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from skillforge import REPO_ROOT

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from skillforge.arms.b_docs import build_b_docs, write_b_docs  # noqa: E402
from skillforge.arms.context import CONTEXTS_DIR, skill_context, skill_dir  # noqa: E402
from skillforge.config import Config, load_config  # noqa: E402
from skillforge.envs import ENV_NAMES, make_env  # noqa: E402
from skillforge.forge.mentor import mentor_round  # noqa: E402
from skillforge.forge.skill import copy_package, write_package  # noqa: E402
from skillforge.forge.teacher import teach  # noqa: E402
from skillforge.harness.common import make_client  # noqa: E402
from skillforge.llm.client import CallContext, LLMClient  # noqa: E402
from skillforge.prereg import require_frozen  # noqa: E402

DRY_RUN_THRESHOLD = 1.0


class ForgeFailed(RuntimeError):
    pass


def ledger_costs(client: LLMClient) -> dict[str, Any]:
    by_role: dict[str, float] = {}
    unknown = 0
    for line in client.ledger_path.read_text().splitlines():
        r = json.loads(line)
        if r["run_id"] != client.run_id:
            continue
        if r["cost_usd"] is None:
            unknown += 1
            continue
        key = r["role"] if r["role"] != "student" else f"student:{r['arm']}"
        by_role[key] = by_role.get(key, 0.0) + r["cost_usd"]
    return {"by_role_usd": by_role, "total_usd": sum(by_role.values()), "calls_without_price": unknown}


async def run_forge(cfg: Config, env_name: str, *, dry_run: bool, contexts_root: Path | None = None,
                    env=None, prereg_dir: Path | None = None) -> Path:
    ec = getattr(cfg.experiment.envs, env_name)
    if dry_run:
        threshold = ec.correct_threshold if ec.correct_threshold is not None else DRY_RUN_THRESHOLD
    else:
        require_frozen(env_name, cfg, **({"prereg_dir": prereg_dir} if prereg_dir else {}))  # also guarantees correct_threshold was set at freeze time
        threshold = ec.correct_threshold
    env = env or make_env(env_name, cfg)
    client = make_client(cfg, env, dry_run)
    root = contexts_root or (cfg.runs_dir / "dry_run" / "contexts" / client.run_id if dry_run else CONTEXTS_DIR)
    # contexts/<env>/U (an external tool's skill, imported before the forge) is not a forge result.
    if any((root / env_name / n).exists() for n in ("C0", "C1", "B_docs", "forge.json")):
        raise ForgeFailed(f"{root / env_name} already exists; refusing to overwrite a forge result")
    work = (cfg.runs_dir / ("dry_run/forge" if dry_run else "forge") / client.run_id)
    work.mkdir(parents=True, exist_ok=True)
    eval_sem = asyncio.Semaphore(cfg.runtime.eval_concurrency)
    record: dict[str, Any] = {"env": env_name, "run_id": client.run_id, "dry_run": dry_run,
                              "correct_threshold": threshold, "contexts_root": str(root)}

    def save() -> Path:
        out = root / env_name / "forge.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        record["costs"] = ledger_costs(client)
        out.write_text(json.dumps(record, indent=2, default=str) + "\n")
        return out

    # ---- teacher: v1
    res, teacher_run, tpols = await teach(cfg, env, client, dry_run=dry_run, workdir=work, eval_sem=eval_sem)
    record["teacher"] = {"practice_run": teacher_run, "attempts": [a.__dict__ for a in res.attempts],
                         "refused": res.refused,
                         "validator_policies_from": [i.instance_id for i, _ in tpols]}  # ids only
    if res.files is None:
        save()
        raise ForgeFailed("teacher produced no valid skill v1; see forge.json")
    last = res.attempts[-1].info
    v1 = write_package(skill_dir(env_name, "C1", 1, root), res.files, {
        "version": 1, "parent": None, "token_count": last["validation"]["token_count"],
        "change_log": "initial version compiled by the teacher", "teacher_run": teacher_run,
        "validation": last["validation"],
    })
    copy_package(v1, skill_dir(env_name, "C0", 1, root), {"note": "fixed copy of C1/v1; never rewritten"})

    # ---- mentor: v2..v(n+1)
    record["rounds"] = []
    for k in range(1, cfg.experiment.mentor_rounds + 1):
        record["rounds"].append(await mentor_round(cfg, env, client, k, contexts_root=root, dry_run=dry_run,
                                                   threshold=threshold, workdir=work, eval_sem=eval_sem,
                                                   teacher_policies=tpols,
                                                   history=[r["summary"] for r in record["rounds"]]))
        save()

    # ---- B_docs: generic docs cut to the final skill's length (only if B_docs is an arm)
    if "B_docs" not in cfg.experiment.arms:
        record["b_docs"] = None
        return save()
    final = skill_dir(env_name, "C1", cfg.experiment.mentor_rounds + 1, root)
    text, _ = skill_context(final)
    target = await client.count_text_tokens(CallContext(role="util", arm="C1", phase="forge"),
                                            cfg.experiment.student_model, text)
    bd_text, n = await build_b_docs(client, cfg, env_name, target, getattr(env, "api_module", None), phase="forge")
    write_b_docs(env_name, bd_text, n, target, str(final), root=root)
    record["b_docs"] = {"tokens": n, "target_tokens": target}
    return save()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=ENV_NAMES)
    ap.add_argument("--dry-run", action="store_true", help="mock model; contexts go to runs/dry_run/contexts/")
    a = ap.parse_args(argv)
    out = asyncio.run(run_forge(load_config(), a.env, dry_run=a.dry_run))
    print(f"wrote {out}")
    print(json.dumps(json.loads(out.read_text())["costs"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
