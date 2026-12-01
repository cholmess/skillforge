"""Budget watch (plan section 6.6): read each person's runs/calls.jsonl and warn at 70% of the cap.

Spend is summed the way llm/client.py does it: cost_usd of every non-dry-run call.
Reports only: always exits 0.

    uv run python scripts/checks/budget.py overcooked=runs/calls.jsonl:10 jobshop=/path/calls.jsonl:5
    uv run python scripts/checks/budget.py      # this clone: runs/calls.jsonl, cap from $SKILLFORGE_CONFIG
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

WARN_AT = 0.7


def spent(ledger: Path) -> float:
    if not ledger.exists():
        return 0.0
    total = 0.0
    for line in ledger.read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            if not rec.get("dry_run") and rec.get("cost_usd"):
                total += rec["cost_usd"]
    return total


def status(name: str, ledger: Path, cap: float) -> str:
    s = spent(ledger)
    frac = s / cap if cap > 0 else float("inf")
    flag = "OVER CAP" if frac >= 1 else "WARN (stop and tell the group)" if frac >= WARN_AT else "ok"
    return f"{name:<12} ${s:8.4f} of ${cap:.2f} ({frac:6.1%})  {flag}  [{ledger}]"


def parse(arg: str) -> tuple[str, Path, float]:
    name, rest = arg.split("=", 1)
    path, cap = rest.rsplit(":", 1)
    return name, Path(path), float(cap)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        targets = [parse(a) for a in sys.argv[1:]]
    else:
        from skillforge.config import load_config

        cfg = load_config()
        targets = [("this clone", cfg.runs_dir / "calls.jsonl", cfg.runtime.max_usd)]
    print("\n".join(status(*t) for t in targets))
