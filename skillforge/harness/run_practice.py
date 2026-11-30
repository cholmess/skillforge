"""Run arms on PRACTICE instances (public seeds). Outputs go to runs/practice/<run_id>/.

The forge (Phase 4) calls `run_practice` for the teacher's solves and each mentor round; the
mentor reads only runs/practice/.

    uv run python -m skillforge.harness.run_practice --env overcooked --dry-run
    uv run python -m skillforge.harness.run_practice --env overcooked --arms C1 --snapshot 2 --instances 0,1,2
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from skillforge import REPO_ROOT

if str(REPO_ROOT) not in sys.path:  # the editable-install .pth may be hidden on macOS
    sys.path.insert(0, str(REPO_ROOT))

from pathlib import Path  # noqa: E402

from skillforge.arms import ArmSpec  # noqa: E402
from skillforge.arms.context import CONTEXTS_DIR  # noqa: E402
from skillforge.config import Config, load_config  # noqa: E402
from skillforge.envs import make_env  # noqa: E402
from skillforge.harness.common import make_client, resolve_arms  # noqa: E402
from skillforge.harness.runner import Job, public_seed, run_dir, run_jobs, summarize  # noqa: E402


def practice_eval_seed(instance_id: str) -> int:
    """Public, fixed per instance (the same for every arm and repeat, so rounds are comparable)."""
    return public_seed("practice-eval", instance_id)


async def run_practice(cfg: Config, env_name: str, arms: list[str], *, instances: list[int] | None,
                       repeats: int, dry_run: bool, snapshots: list[int] | None = None,
                       env=None, client=None, specs: list[ArmSpec] | None = None,
                       contexts_root: Path = CONTEXTS_DIR, out_name: str | None = None,
                       phase: str | None = None) -> tuple[list[dict], str]:
    """`specs` overrides `arms` (the forge passes teacher / candidate specs directly).
    `out_name` puts this run in a subdirectory of the run dir (one per forge step)."""
    env = env or make_env(env_name, cfg)
    client = client or make_client(cfg, env, dry_run)
    phase = phase or ("dry_run" if dry_run else "practice")
    if specs is None:
        specs = await resolve_arms(client, cfg, env, arms, dry_run=dry_run, phase=phase,
                                   snapshots=snapshots, contexts_root=contexts_root)
    insts = env.practice_instances()
    if instances is not None:
        insts = [insts[i] for i in instances]
    jobs = [Job(a, inst, r, practice_eval_seed(inst.instance_id))
            for inst in insts for a in specs for r in range(repeats)]
    out = run_dir(cfg, "practice", client.run_id, dry_run)
    if out_name:
        out = out / out_name
    rows = await run_jobs(client, env, jobs, phase=phase, out=out, save_replays=False, hide_seeds=False,
                          meta={"split": "practice", "repeats": repeats,
                                "instances": [i.instance_id for i in insts]})
    return rows, str(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=["overcooked", "jobshop", "forecast"])
    ap.add_argument("--arms", help="comma-separated (default: all arms in a dry run; required otherwise)")
    ap.add_argument("--instances", help="comma-separated practice instance indices (dry-run default: 0)")
    ap.add_argument("--repeats", type=int, help="repeats per arm x instance (default 1)")
    ap.add_argument("--snapshot", type=int, action="append", help="skill version(s) for C1 (default: config)")
    ap.add_argument("--dry-run", action="store_true", help="mock model, no API calls, tiny counts")
    a = ap.parse_args(argv)
    cfg = load_config()
    if a.arms:
        arms = a.arms.split(",")
    elif a.dry_run:
        arms = list(cfg.experiment.arms)
    else:
        ap.error("--arms is required for a real practice run")
    inst = [int(x) for x in a.instances.split(",")] if a.instances else ([0] if a.dry_run else None)
    rows, out = asyncio.run(run_practice(cfg, a.env, arms, instances=inst, repeats=a.repeats or 1,
                                         dry_run=a.dry_run, snapshots=a.snapshot))
    print(summarize(rows))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
