"""Course review, automated part (plan section 6.6): lint every forged course package.

Runs the harness's own static rules (forge/skill.py) on each package under contexts/<env>/:
the 25-line snippet limit, the 120-line package limit, no complete policy, allowed imports.
Then lists the files for the manual read (hints and snippets only, no copyable policy).
Reports only: always exits 0, never edits a package.

    uv run python scripts/checks/course_lint.py                 # every env under contexts/
    uv run python scripts/checks/course_lint.py --env jobshop
"""

from __future__ import annotations

import argparse
from pathlib import Path

from skillforge import REPO_ROOT
from skillforge.config import load_config
from skillforge.forge.skill import read_files, static_problems

# Entry points the env drivers call: Overcooked, job-shop, dedupe, invoices, forecasting.
METHODS = ("action", "choose", "resolve", "extract", "forecast", "predict")


def lint(contexts: Path, env: str | None) -> list[str]:
    cfg = load_config(REPO_ROOT / "config.yaml")  # limits are shared; never $SKILLFORGE_CONFIG
    fc = cfg.experiment.forge
    out = [f"limits: snippet <= {fc.snippet_max_lines} lines, package <= {fc.package_max_code_lines} lines"]
    pkgs = sorted(p.parent for p in contexts.glob(f"{env or '*'}/**/SKILL.md"))
    if not pkgs:
        return out + [f"no course packages under {contexts}/{env or '*'} yet"]
    for d in pkgs:
        e = d.relative_to(contexts).parts[0]
        probs, total = static_problems(read_files(d), cfg, allowed_imports=list(cfg.experiment.sandbox.allowed_imports),
                                       extra_allowed_modules=[f"skillforge.envs.{e}.api"], methods=METHODS)
        out.append(f"{'FAIL' if probs else 'ok  '} {d.relative_to(contexts)} ({total} code lines)")
        out += [f"     - {p}" for p in probs]
        out.append("     manual read: " + ", ".join(sorted(read_files(d))))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--env")
    ap.add_argument("--contexts", type=Path, default=REPO_ROOT / "contexts")
    a = ap.parse_args()
    print("\n".join(lint(a.contexts, a.env)))
