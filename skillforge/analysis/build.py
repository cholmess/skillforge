"""Build the static results for the web app: web/public/results.json + web/public/replays/.

    uv run python -m skillforge.analysis.build              # latest real test run per env
    uv run python -m skillforge.analysis.build --dry-run    # latest dry runs (flagged in the JSON)

Per env: mean score per arm with paired bootstrap 95% CIs, the preregistered contrasts, the
learning curve over skill snapshots, costs, cost per correct result and break-even, plus
preregistration info (experiment hash, manifest hash, commit). Replays for D, C1 at its last
snapshot and A are copied for every test instance.

Wording rule (spec): a difference is only described as higher/lower when its 95% CI excludes
zero; the JSON carries `excludes_zero` so the web app follows the same rule.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skillforge import REPO_ROOT

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from skillforge.analysis import economics as econ  # noqa: E402
from skillforge.analysis.stats import N_BOOT, SEED, Bootstrap, instance_means  # noqa: E402
from skillforge.arms.context import CONTEXTS_DIR  # noqa: E402
from skillforge.config import Config, load_config  # noqa: E402
from skillforge.envs import ENV_NAMES  # noqa: E402
from skillforge.prereg import ANALYSIS_PLAN, PREREG_DIR, verify  # noqa: E402

WEB_PUBLIC = REPO_ROOT / "web" / "public"
ENVS = ENV_NAMES
ARM_ORDER = ["A", "B_docs", "C0", "C1", "U", "D"]
REPLAY_ARMS = ("D", "C1_last", "A")
# Dry runs only, when correct_threshold is not set yet: placeholders, flagged in the output.
DRY_RUN_THRESHOLDS = {"overcooked": 1.0, "jobshop": 0.3, "forecast": 0.3, "invoices": 0.3, "dedupe": 0.3}


def latest_run(base: Path) -> Path | None:
    runs = sorted(p for p in base.glob("*") if (p / "results.jsonl").exists()) if base.exists() else []
    return runs[-1] if runs else None


def find_test_run(cfg: Config, env: str, dry_run: bool) -> Path | None:
    base = cfg.runs_dir / ("dry_run/test" if dry_run else "test")
    runs = sorted(p for p in base.glob("*") if (p / "run.json").exists()
                  and json.loads((p / "run.json").read_text()).get("env") == env) if base.exists() else []
    return runs[-1] if runs else None


def find_forge(cfg: Config, env: str, dry_run: bool) -> Path | None:
    if not dry_run:
        f = CONTEXTS_DIR / env / "forge.json"
        return f if f.exists() else None
    fs = sorted((cfg.runs_dir / "dry_run" / "contexts").glob(f"*/{env}/forge.json"))
    return fs[-1] if fs else None


def prereg_info(cfg: Config, env: str, prereg_dir: Path | None = None) -> dict[str, Any]:
    prereg_dir = prereg_dir or PREREG_DIR  # resolved at call time (tests point it elsewhere)
    d = prereg_dir / env
    if not (d / "MANIFEST.sha256").exists():
        return {"frozen": False}
    frozen = json.loads((d / "frozen.json").read_text())  # design only; the hidden seeds file is never read
    problems = verify(env, cfg, prereg_dir)
    return {
        "frozen": True,
        "created_at": frozen["created_at"],
        "git_head_at_freeze": frozen.get("git_head_at_freeze"),
        "git_dirty_at_freeze": frozen.get("git_dirty_at_freeze"),
        "experiment_hash": frozen["experiment_hash"],
        "manifest_sha256": hashlib.sha256((d / "MANIFEST.sha256").read_bytes()).hexdigest(),
        "verifies_now": not problems,
        "problems": problems,
    }


def _label_key(label: str) -> tuple:
    arm, _, v = label.partition("@v")
    return (ARM_ORDER.index(arm) if arm in ARM_ORDER else 99, int(v) if v else 0)


def analyze_env(cfg: Config, env: str, run_dir: Path, forge_json: Path | None, *, dry_run: bool,
                out_dir: Path = WEB_PUBLIC) -> dict[str, Any]:
    run = json.loads((run_dir / "run.json").read_text())
    rows = [json.loads(x) for x in (run_dir / "results.jsonl").read_text().splitlines() if x.strip()]
    warnings: list[str] = []

    threshold = getattr(cfg.experiment.envs, env).correct_threshold
    threshold_note = None
    if threshold is None and dry_run:
        threshold, threshold_note = DRY_RUN_THRESHOLDS[env], "dry-run placeholder (correct_threshold not set)"
    elif threshold is None:
        warnings.append("correct_threshold is not set: correct-result metrics unavailable")

    infra = [r for r in rows if r.get("infra_error")]
    if infra:
        warnings.append(f"{len(infra)} result(s) with infrastructure errors are excluded; rerun them")

    means = instance_means(rows)
    labels = sorted(means, key=_label_key)
    boot = Bootstrap(means)
    if boot.dropped:
        warnings.append(f"instances missing for some arms were dropped from paired stats: {boot.dropped}")
    c1 = [lab for lab in labels if lab.startswith("C1@v")]
    c1_last = c1[-1] if c1 else None

    ledger_path = cfg.runs_dir / ("dry_run/calls.jsonl" if dry_run else "calls.jsonl")
    costs, complete = econ.solve_costs(cfg, econ.read_ledger(ledger_path, run["run_id"]))
    if not complete:
        warnings.append("some calls have no price (fill in config pricing): costs unavailable")
    unlogged = [r for r in rows if not r.get("infra_error")
                and (r["arm"], r["snapshot"], r["instance_id"], r["repeat"]) not in costs]
    if complete and unlogged:
        # Never report a missing cost as $0.
        complete = False
        warnings.append(f"{len(unlogged)} result(s) have no calls in {ledger_path.name}: costs unavailable")
    per_arm_cost = econ.arm_costs(rows, costs, complete, threshold)

    arms = []
    for lab in labels:
        first = next(r for r in rows if r["label"] == lab)
        rs = [r for r in rows if r["label"] == lab and not r.get("infra_error")]
        arms.append({
            "label": lab, "arm": first["arm"], "model": first["model"], "snapshot": first["snapshot"],
            "n_results": len(rs), "valid_rate": sum(bool(r["valid"]) for r in rs) / len(rs) if rs else None,
            "context_tokens": first.get("context_tokens"),
            **boot.mean_ci(lab),
            "cost": per_arm_cost.get(lab),
        })

    contrasts = {}
    if c1_last:
        for name, spec in ANALYSIS_PLAN["contrasts"].items():
            other = spec.split(" - ")[1]
            other_label = "C0@v1" if other == "C0" else other
            if other_label in means:
                contrasts[name] = boot.contrast(c1_last, other_label)
        if "C1@v1" in means and "C0@v1" in means:
            # Same context (skill v1) in both: any difference is sampling noise.
            contrasts["noise_check_C1v1_vs_C0"] = boot.contrast("C1@v1", "C0@v1")

    one_time = None
    if forge_json is not None:
        forge = json.loads(forge_json.read_text())
        one_time = econ.one_time_cost(cfg, econ.read_ledger(ledger_path, forge["run_id"]))
        one_time["forge_run_id"] = forge["run_id"]
    else:
        warnings.append("no forge record found: one-time cost C0 unknown")

    c_f = (per_arm_cost.get("D") or {}).get("per_correct")
    c_h = (per_arm_cost.get(c1_last) or {}).get("per_correct") if c1_last else None
    be = econ.break_even(one_time["total"] if one_time else None, c_f, c_h)
    if not complete:
        be = {**be, "status": "unavailable", "n_star": None, "reason": "prices missing"}

    replays = export_replays(env, run_dir, rows, c1_last, out_dir)

    return {
        "env": env,
        "dry_run": dry_run,
        "test_run": {"run_id": run["run_id"], "git_head": run.get("git_head"), "repeats": run.get("repeats"),
                     "instances": run.get("instances"), "experiment_hash": run.get("experiment_hash")},
        "prereg": prereg_info(cfg, env),
        "correct_threshold": threshold,
        "correct_threshold_note": threshold_note,
        "bootstrap": {"resamples": N_BOOT, "seed": SEED, "unit": "test instance (mean over repeats)",
                      "n_instances": len(boot.instances)},
        "arms": arms,
        "contrasts": contrasts,
        "learning_curve": [{"snapshot": int(lab.split("@v")[1]), **boot.mean_ci(lab)} for lab in c1],
        "economics": {"one_time": one_time, "break_even": be, "c1_label": c1_last},
        "replays": replays,
        "warnings": warnings,
    }


def export_replays(env: str, run_dir: Path, rows: list[dict[str, Any]], c1_last: str | None,
                   out_dir: Path) -> list[dict[str, Any]]:
    labels = [{"D": "D", "A": "A", "C1_last": c1_last}[k] for k in REPLAY_ARMS]
    labels = [lab for lab in labels if lab]
    dst_root = out_dir / "replays" / env
    if dst_root.exists():
        shutil.rmtree(dst_root)
    out = []
    for iid in sorted({r["instance_id"] for r in rows}):
        files = {}
        for lab in labels:
            src = run_dir / "replays" / lab / f"{iid}_r0.json"
            if src.exists():
                rel = Path("replays") / env / iid / f"{lab.replace('@', '_')}.json"
                (out_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, out_dir / rel)
                files[lab] = "/" + rel.as_posix()
        if files:
            out.append({"instance_id": iid, "files": files})
    return out


def build(cfg: Config, *, dry_run: bool, envs: tuple[str, ...] = ENVS, out_dir: Path = WEB_PUBLIC) -> Path:
    results: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
        "hypothesis": ("Can a frontier model (Claude Fable 5.2) transfer a complex capability to a cheap "
                       "model (Claude Haiku 5.5) so that the cheap model solves new problems close to the "
                       "frontier model's level, at a lower cost per correct result?"),
        "models": {"teacher": cfg.experiment.teacher_model, "student": cfg.experiment.student_model},
        "analysis_plan": ANALYSIS_PLAN,
        "envs": {},
    }
    for env in envs:
        run_dir = find_test_run(cfg, env, dry_run)
        if run_dir is None:
            continue
        results["envs"][env] = analyze_env(cfg, env, run_dir, find_forge(cfg, env, dry_run),
                                           dry_run=dry_run, out_dir=out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "results.json"
    out.write_text(json.dumps(results, indent=1) + "\n")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="use the latest dry runs (output is flagged)")
    ap.add_argument("--env", action="append", choices=ENVS)
    a = ap.parse_args(argv)
    out = build(load_config(), dry_run=a.dry_run, envs=tuple(a.env) if a.env else ENVS)
    res = json.loads(out.read_text())
    for env, r in res["envs"].items():
        print(f"[{env}] run {r['test_run']['run_id']}  threshold {r['correct_threshold']}")
        for arm in r["arms"]:
            ci = arm["ci"]
            print(f"  {arm['label']:<8} mean {arm['mean']:.3f}  95% CI [{ci[0]:.3f}, {ci[1]:.3f}]")
        for w in r["warnings"]:
            print(f"  warning: {w}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
