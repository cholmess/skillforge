"""Test runner. The only module allowed to load hidden test seeds.

A real run executes exactly the preregistered design: every arm x every test instance x
`repeats`, with C1 at each skill snapshot. It refuses to start unless prereg/<env> verifies
against the current config and code, prices are filled in, and every arm's context exists.
Every arm and repeat on an instance is scored on the same hidden evaluation seed (paired).

    uv run python -m skillforge.harness.run_test --env overcooked --dry-run
    uv run python -m skillforge.harness.run_test --env overcooked

A dry run never touches prereg/: it uses public stand-in seeds, a mock model and 1 instance x
1 repeat by default, and writes to runs/dry_run/test/.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from skillforge import REPO_ROOT

if str(REPO_ROOT) not in sys.path:  # the editable-install .pth may be hidden on macOS
    sys.path.insert(0, str(REPO_ROOT))

from pathlib import Path  # noqa: E402

from skillforge.config import Config, load_config  # noqa: E402
from skillforge.envs import make_env  # noqa: E402
from skillforge.harness.common import make_client, resolve_arms  # noqa: E402
from skillforge.harness.runner import Job, public_seed, run_dir, run_jobs, summarize  # noqa: E402
from skillforge.prereg import load_test_seeds, require_frozen  # noqa: E402


def check_preregistration(env: str, cfg: Config, **kw) -> list[int]:
    """Refuse to run unless prereg/<env> matches config and code; return the test seeds."""
    require_frozen(env, cfg, **kw)
    return load_test_seeds(env, cfg, **kw)


async def run_test(cfg: Config, env_name: str, *, dry_run: bool, arms: list[str] | None = None,
                   n_instances: int | None = None, repeats: int | None = None,
                   contexts_root: Path | None = None) -> tuple[list[dict], str]:
    """`contexts_root` (dry run only) points at a dry-run forge's contexts."""
    arms = arms or list(cfg.experiment.arms)
    if dry_run:
        n = n_instances or 1
        seeds = [public_seed("dry-run-test", i) for i in range(n)]
        reps = repeats or 1
    else:
        if (arms != list(cfg.experiment.arms) or n_instances is not None or repeats is not None
                or contexts_root is not None):
            raise ValueError("a real test run executes the full preregistered design; subsets are dry-run only")
        seeds = check_preregistration(env_name, cfg)  # verifies the freeze first
        reps = cfg.experiment.repeats

    env = make_env(env_name, cfg)
    client = make_client(cfg, env, dry_run)  # real: refuses without prices
    phase = "dry_run" if dry_run else "test"
    specs = await resolve_arms(client, cfg, env, arms, dry_run=dry_run, phase=phase,  # real: refuses without contexts
                               **({"contexts_root": contexts_root} if contexts_root else {}))
    insts = env.test_instances(seeds)
    jobs = [Job(a, inst, r, seed) for inst, seed in zip(insts, seeds) for a in specs for r in range(reps)]
    out = run_dir(cfg, "test", client.run_id, dry_run)
    rows = await run_jobs(client, env, jobs, phase=phase, out=out, save_replays=True, hide_seeds=not dry_run,
                          meta={"split": "test", "repeats": reps, "instances": [i.instance_id for i in insts],
                                "experiment_hash": cfg.experiment.canonical_hash(env_name)})
    return rows, str(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=["overcooked", "jobshop", "forecast"])
    ap.add_argument("--dry-run", action="store_true", help="mock model, stand-in seeds, no API calls")
    ap.add_argument("--arms", help="dry run only: comma-separated subset")
    ap.add_argument("--instances", type=int, help="dry run only: number of instances (default 1)")
    ap.add_argument("--repeats", type=int, help="dry run only: repeats (default 1)")
    ap.add_argument("--contexts-root", type=Path,
                    help="dry run only: contexts written by a dry-run forge (runs/dry_run/contexts/<run_id>)")
    a = ap.parse_args(argv)
    if not a.dry_run and (a.arms or a.instances or a.repeats or a.contexts_root):
        ap.error("--arms/--instances/--repeats/--contexts-root are dry-run only; a real run follows the preregistration")
    cfg = load_config()
    rows, out = asyncio.run(run_test(cfg, a.env, dry_run=a.dry_run, arms=a.arms.split(",") if a.arms else None,
                                     n_instances=a.instances, repeats=a.repeats,
                                     contexts_root=a.contexts_root))
    print(summarize(rows))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
