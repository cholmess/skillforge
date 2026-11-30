"""Freeze the preregistration for one environment.

    uv run python prereg/freeze.py --env overcooked

Writes prereg/<env>/{frozen.json, test_seeds.json, MANIFEST.sha256}. Commit prereg/ to git
before any teaching run. Verify at any time with:

    uv run python prereg/freeze.py --env overcooked --verify
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root; see pyproject note

from skillforge.config import load_config  # noqa: E402
from skillforge.envs import ENV_NAMES  # noqa: E402
from skillforge.prereg import PreregError, freeze, verify  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=ENV_NAMES)
    ap.add_argument("--config", default=None)
    ap.add_argument("--verify", action="store_true", help="check the existing freeze instead of creating one")
    args = ap.parse_args()
    cfg = load_config(args.config)

    if args.verify:
        problems = verify(args.env, cfg)
        if problems:
            print("FAILED:\n  " + "\n  ".join(problems))
            return 1
        print(f"OK: prereg/{args.env} matches the current config and code")
        return 0

    try:
        out = freeze(args.env, cfg)
    except PreregError as e:
        print(f"refused: {e}")
        return 1
    print(f"frozen -> {out}\nNext: git add prereg/ && git commit -m 'Freeze preregistration ({args.env})'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
