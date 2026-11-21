"""Reading practice traces for the teacher and mentor. Isolation is enforced here, in code.

Every path the forge reads run outputs from goes through `practice_path`, which refuses
anything outside runs/practice/ (runs/dry_run/practice/ in a dry run). Test outputs live in
runs/test/ and can therefore never reach a teacher or mentor prompt.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from skillforge.config import Config

CODE_CHARS = 12000   # per final policy in a digest
TEXT_CHARS = 1500    # per final assistant message
ERROR_CHARS = 600


class IsolationError(RuntimeError):
    pass


def practice_root(cfg: Config, dry_run: bool) -> Path:
    return (cfg.runs_dir / "dry_run" / "practice") if dry_run else (cfg.runs_dir / "practice")


def practice_path(path: Path, cfg: Config, dry_run: bool) -> Path:
    root = practice_root(cfg, dry_run).resolve()
    p = Path(path).resolve()
    if not p.is_relative_to(root):
        raise IsolationError(f"forge may only read practice outputs under {root}; refused {p}")
    return p


def load_round(run_path: Path, cfg: Config, dry_run: bool, labels: set[str] | None = None) -> list[dict[str, Any]]:
    """Rows + transcripts of one practice run directory, sorted by instance."""
    d = practice_path(run_path, cfg, dry_run)
    records = []
    for line in (d / "results.jsonl").read_text().splitlines():
        row = json.loads(line)
        if labels is not None and row["label"] not in labels:
            continue
        t = practice_path(d / "transcripts" / row["label"] / row["instance_id"] / f"r{row['repeat']}.json", cfg, dry_run)
        records.append(json.loads(t.read_text()))
    return sorted(records, key=lambda r: (r["instance_id"], r["row"]["repeat"]))


def _map(record: dict[str, Any]) -> str | None:
    for m in record.get("transcript", []):
        if m["role"] == "user" and isinstance(m["content"], str):
            g = re.search(r"```\n(.*?)\n```", m["content"], re.S)
            return g.group(1) if g else None
    return None


def _final_text(record: dict[str, Any]) -> str:
    for m in reversed(record.get("transcript", [])):
        if m["role"] == "assistant" and isinstance(m["content"], list):
            t = "".join(b.get("text", "") for b in m["content"] if b.get("type") == "text").strip()
            if t:
                return t[-TEXT_CHARS:]
    return ""


def digest(records: list[dict[str, Any]]) -> str:
    """Plain-text summary of practice solves: map, outcome, dev history, final code."""
    out = []
    for r in records:
        row = r["row"]
        ev = r.get("eval") or {}
        lines = [f"### {row['instance_id']} (repeat {row['repeat']})"]
        if (m := _map(r)) is not None:
            lines += ["Map:", "```", m, "```"]
        score = "n/a (infrastructure error)" if row.get("infra_error") else f"{row['score']:.2f}"
        lines.append(f"Final score: {score}; valid: {row.get('valid')}; code came from: {row['final_source']}")
        if row.get("soups_per_episode") is not None:
            lines.append(f"Soups per episode: {row['soups_per_episode']}")
        if ev.get("error"):
            lines.append(f"Final error ({ev.get('error_kind')}): {ev['error'][-ERROR_CHARS:]}")
        for k, dc in enumerate(r.get("dev_calls", []), 1):
            s = f"run_dev #{k}: score {dc['score']:.2f}, valid {dc['valid']}"
            if dc.get("error"):
                s += f", error ({dc['error_kind']}): {dc['error'][-ERROR_CHARS:]}"
            if dc.get("validator_messages"):
                s += f", validator messages: {dc['validator_messages'][:5]}"
            lines.append(s)
        if (t := _final_text(r)):
            lines += ["Solver's last message (truncated):", t]
        if r.get("final_code"):
            lines += ["Final policy:", "```python", r["final_code"][:CODE_CHARS], "```"]
        out.append("\n".join(lines))
    return "\n\n".join(out)


def teacher_policies(run_path: Path, cfg: Config, dry_run: bool) -> dict[str, str]:
    """instance_id -> the teacher's final policy code, for valid solves only.

    Used internally to check a package's validators.py runs on working policies. These
    policies are never written into a skill package or shown to the student.
    """
    out: dict[str, str] = {}
    for r in load_round(run_path, cfg, dry_run):
        if r["row"].get("valid") and r.get("final_code"):
            out.setdefault(r["row"]["instance_id"], r["final_code"])
    return out
