"""Collect the four cases and write the final report (Person 1, SKILLFORGE_4CASES_PLAN.md).

Each owner, on the machine that ran their case (with SKILLFORGE_CONFIG=config.<env>.yaml):

    uv run python scripts/aggregate.py pack --env <env>      # -> results/<env>/

Person 1, with every results/<env>/ on one machine:

    uv run python scripts/aggregate.py check-configs         # shared experiment sections identical?
    uv run python scripts/aggregate.py build                 # -> web/public/results.json, reports/summary.md

A bundle (results/<env>/) is everything the analysis needs, because runs/ is git-ignored and the
ledger is per machine:

    bundle.json          env, run ids, experiment hash, commit
    config.yaml          the config the case ran with (thresholds and prices included)
    test/<run_id>/       the test-run folder, unchanged
    calls.jsonl          the ledger records of that test run and of its forge run
    forge.json           contexts/<env>/forge.json (one-time cost record), when there is one

`build` runs the preregistered analysis (skillforge.analysis.build.analyze_env) once per case,
each with its own config, and adds the hackathon table: C1 quality and cost per correct result
as a percentage of D, time per solve, break-even, and whether the success criterion was met
(C1 >= 90% of D's quality at <= 30% of its cost per correct result).

`--dry-run` on pack/build uses the latest dry runs and keeps everything under runs/dry_run/, so
mock numbers never reach results/ or reports/.
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

CASES = ("overcooked", "jobshop", "forecast", "invoices")
# Success criterion from the plan: C1 reaches >= 90% of D's quality at <= 30% of D's cost per
# correct result.
QUALITY_MIN = 0.90
COST_MAX = 0.30
# experiment.forge keys that are per env (hashed per env), so they may differ between cases.
PER_ENV_FORGE_KEYS = ("round_instances", "validation_instances")
MISSING = "<missing>"


# --------------------------------------------------------------------------- shared config check


def shared_experiment(raw: dict[str, Any]) -> dict[str, Any]:
    """The part of `experiment` that must be identical in every case's config."""
    ex = copy.deepcopy(raw.get("experiment") or {})
    ex.pop("envs", None)
    if isinstance(ex.get("forge"), dict):
        for k in PER_ENV_FORGE_KEYS:
            ex["forge"].pop(k, None)
    return ex


def _flatten(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flatten(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def compare_shared(configs: dict[str, dict[str, Any]]) -> list[str]:
    """One line per shared experiment key whose value is not the same in every config."""
    flats = {name: _flatten(shared_experiment(raw)) for name, raw in configs.items()}
    diffs = []
    for key in sorted(set().union(*flats.values())) if flats else []:
        vals = {name: f.get(key, MISSING) for name, f in flats.items()}
        if len({json.dumps(v, sort_keys=True, default=str) for v in vals.values()}) > 1:
            diffs.append(f"experiment.{key}: " + "; ".join(f"{n} = {v!r}" for n, v in vals.items()))
    return diffs


def _load_raw(path: Path) -> dict[str, Any]:
    with open(path) as f:
        return yaml.safe_load(f) or {}


def default_config_files(results_dir: Path) -> list[Path]:
    """config.<env>.yaml in the repo root, else the copy delivered in results/<env>/."""
    files = []
    for env in CASES:
        for p in (REPO_ROOT / f"config.{env}.yaml", results_dir / env / "config.yaml"):
            if p.exists():
                files.append(p)
                break
    return files


def cmd_check_configs(a: argparse.Namespace) -> int:
    files = [Path(f) for f in a.files] or default_config_files(Path(a.results_dir))
    base = Path(a.base)
    if not a.files and base.exists():
        files.append(base)
    if len(files) < 2:
        print(f"found {len(files)} config file(s); need at least 2 to compare")
        return 1
    names = [str(p.relative_to(REPO_ROOT)) if p.is_relative_to(REPO_ROOT) else str(p) for p in files]
    diffs = compare_shared({n: _load_raw(p) for n, p in zip(names, files)})
    print("compared: " + ", ".join(names))
    if diffs:
        print("DIFFERENT shared experiment sections (results are not comparable):")
        for d in diffs:
            print("  " + d)
        return 1
    print("OK: shared experiment sections are identical")
    return 0


# --------------------------------------------------------------------------- pack


def _bundle_root(results_dir: str | None, dry_run: bool) -> Path:
    if results_dir:
        return Path(results_dir).resolve()
    return REPO_ROOT / "runs" / "dry_run" / "results" if dry_run else REPO_ROOT / "results"


def _ledger_rel(dry_run: bool) -> str:
    # Same relative path analyze_env reads under cfg.runs_dir.
    return "dry_run/calls.jsonl" if dry_run else "calls.jsonl"


def _git_head() -> str | None:
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or None
    except Exception:
        return None


def cmd_pack(a: argparse.Namespace) -> int:
    from skillforge.analysis.build import find_forge, find_test_run
    from skillforge.config import config_path, load_config

    cfg_file = config_path()
    cfg = load_config()
    env, dry = a.env, a.dry_run
    if a.test_run:
        run_dir = cfg.runs_dir / ("dry_run/test" if dry else "test") / a.test_run
        if not (run_dir / "run.json").exists():
            print(f"refused: {run_dir}/run.json not found")
            return 1
    else:
        run_dir = find_test_run(cfg, env, dry)
        if run_dir is None:
            print(f"refused: no {'dry-run ' if dry else ''}test run for {env} under {cfg.runs_dir}")
            return 1
    run = json.loads((run_dir / "run.json").read_text())
    if run.get("env") != env:
        print(f"refused: {run_dir} is a {run.get('env')} run, not {env}")
        return 1
    rows = [json.loads(x) for x in (run_dir / "results.jsonl").read_text().splitlines() if x.strip()]
    forge_json = find_forge(cfg, env, dry)
    forge_run_id = json.loads(forge_json.read_text())["run_id"] if forge_json else None

    dest = _bundle_root(a.results_dir, dry) / env
    if dest.exists():
        if not (dest / "bundle.json").exists():
            print(f"refused: {dest} exists and is not a bundle (no bundle.json)")
            return 1
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copytree(run_dir, dest / "test" / run_dir.name)
    shutil.copyfile(cfg_file, dest / "config.yaml")
    if forge_json:
        shutil.copyfile(forge_json, dest / "forge.json")
    # Arm U (external UpSkill skill): its manifest carries the hand-reported generation cost.
    u_manifest = (forge_json.parent if forge_json else REPO_ROOT / "contexts" / env) / "U" / "manifest.json"
    if u_manifest.exists():
        shutil.copyfile(u_manifest, dest / "upskill.json")

    wanted = {run["run_id"], forge_run_id} - {None}
    src_ledger = cfg.runs_dir / _ledger_rel(dry)
    dst_ledger = dest / _ledger_rel(dry)
    dst_ledger.parent.mkdir(parents=True, exist_ok=True)
    counts = dict.fromkeys(wanted, 0)
    with open(dst_ledger, "w") as out:
        for line in (src_ledger.read_text().splitlines() if src_ledger.exists() else []):
            if line.strip() and (rid := json.loads(line)["run_id"]) in wanted:
                out.write(line + "\n")
                counts[rid] += 1

    bundle = {
        "env": env, "dry_run": dry, "packed_at": datetime.now(timezone.utc).isoformat(),
        "config_file": cfg_file.name, "git_head": _git_head(),
        "test_run_id": run["run_id"], "forge_run_id": forge_run_id,
        "experiment_hash": cfg.experiment.canonical_hash(env),
        "n_results": len(rows), "n_jobs": run.get("n_jobs"), "ledger_calls": counts,
    }
    (dest / "bundle.json").write_text(json.dumps(bundle, indent=1) + "\n")

    print(f"packed {env} -> {dest}")
    print(f"  test run {run['run_id']}: {len(rows)} of {run.get('n_jobs')} results, "
          f"{counts[run['run_id']]} ledger calls")
    print(f"  forge run {forge_run_id}: {counts.get(forge_run_id, 0)} ledger calls" if forge_run_id
          else "  WARNING: no forge.json found: one-time cost and break-even will be unavailable")
    if run.get("n_jobs") and len(rows) < run["n_jobs"]:
        print("  WARNING: the test run is incomplete (spend guard or crash?)")
    if any(r.get("infra_error") for r in rows):
        print(f"  WARNING: {sum(bool(r.get('infra_error')) for r in rows)} result(s) with infrastructure errors")
    if run.get("experiment_hash") and run["experiment_hash"] != bundle["experiment_hash"]:
        print(f"  WARNING: {cfg_file.name} is not the config this test run used (experiment hash differs)")
    if not counts[run["run_id"]]:
        print(f"  WARNING: no ledger records for the test run in {src_ledger}: costs will be unavailable")
    return 0


# --------------------------------------------------------------------------- hackathon table


def _arm(res: dict[str, Any], label: str | None) -> dict[str, Any] | None:
    return next((x for x in res["arms"] if x["label"] == label), None)


def quality_ratio(rows: list[dict[str, Any]], c1: str, d: str = "D") -> dict[str, Any]:
    """mean(C1) / mean(D) with a paired bootstrap 95% CI (the analysis's own resamples)."""
    import numpy as np

    from skillforge.analysis.stats import Bootstrap, instance_means

    means = instance_means(rows)
    if c1 not in means or d not in means:
        return {"ratio": None, "ci": [None, None]}
    boot = Bootstrap(means)
    num, den = boot.X[c1], boot.X[d]
    if not len(den) or den.mean() <= 0:
        return {"ratio": None, "ci": [None, None]}
    bn, bd = num[boot.idx].mean(axis=1), den[boot.idx].mean(axis=1)
    if (bd <= 0).any():  # a resample where D scores 0: the ratio has no finite interval
        return {"ratio": float(num.mean() / den.mean()), "ci": [None, None]}
    lo, hi = np.percentile(bn / bd, [2.5, 97.5])
    return {"ratio": float(num.mean() / den.mean()), "ci": [float(lo), float(hi)]}


def solve_seconds(ledger: list[dict[str, Any]]) -> dict[tuple, float]:
    """{(arm, snapshot): mean model time per solve, in seconds}. Time = sum of the API latency
    of every call of a solve; sandbox evaluation time is not included."""
    per_solve: dict[tuple, float] = {}
    for r in ledger:
        ex = r.get("extra") or {}
        if r["role"] not in ("student", "competitor") or ex.get("kind") == "count_tokens":
            continue
        key = (r["arm"], ex.get("snapshot"), r["instance_id"], ex.get("repeat"))
        per_solve[key] = per_solve.get(key, 0.0) + float(r.get("latency_s") or 0.0)
    acc: dict[tuple, list[float]] = {}
    for (arm, snap, _, _), s in per_solve.items():
        acc.setdefault((arm, snap), []).append(s)
    return {k: sum(v) / len(v) for k, v in acc.items()}


def headline(res: dict[str, Any], quality: dict[str, Any], seconds: dict[tuple, float]) -> dict[str, Any]:
    """One row of the final table. Never fills a gap with a guess: a missing input gives
    `met: None` (undetermined) and a reason."""
    c1 = res["economics"]["c1_label"]
    a_c1, a_d = _arm(res, c1), _arm(res, "D")
    row: dict[str, Any] = {"env": res["env"], "c1_label": c1, "quality": quality, "cost_ratio": None,
                           "c1_per_correct": None, "d_per_correct": None, "c1_seconds": None,
                           "d_seconds": None, "break_even": res["economics"]["break_even"],
                           "met": None, "reason": None}
    if a_c1 is None or a_d is None:
        row["reason"] = "arm C1 or D is missing from the test run"
        return row
    row["c1_seconds"] = seconds.get(("C1", a_c1["snapshot"]))
    row["d_seconds"] = seconds.get(("D", None))
    cc, cd = a_c1.get("cost") or {}, a_d.get("cost") or {}
    row["c1_per_correct"], row["d_per_correct"] = cc.get("per_correct"), cd.get("per_correct")
    if row["c1_per_correct"] is not None and row["d_per_correct"]:
        row["cost_ratio"] = row["c1_per_correct"] / row["d_per_correct"]

    q = quality["ratio"]
    if q is None:
        row["reason"] = "D's mean score is 0 or missing: quality relative to D is undefined"
    elif q < QUALITY_MIN:
        row["met"], row["reason"] = False, f"quality is below {QUALITY_MIN:.0%} of D"
    elif cc.get("total") is None or cd.get("total") is None:
        row["reason"] = "costs unavailable (see warnings)"
    elif not cc.get("correct"):
        row["met"], row["reason"] = False, "C1 has no correct result, so no cost per correct result"
    elif not cd.get("correct"):
        row["reason"] = "D has no correct result, so there is no cost per correct result to compare with"
    elif row["cost_ratio"] > COST_MAX:
        row["met"], row["reason"] = False, f"cost per correct result is above {COST_MAX:.0%} of D's"
    else:
        row["met"] = True
        lo = quality["ci"][0]
        if lo is None or lo < QUALITY_MIN:
            row["reason"] = f"point estimate; the 95% CI of the quality ratio reaches below {QUALITY_MIN:.0%}"
    return row


# --------------------------------------------------------------------------- build


def analyze_bundle(bundle_dir: Path, dry_run: bool, web_out: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """(analysis result as in results.json, hackathon-table row) for one delivered case."""
    from skillforge.analysis import economics as econ
    from skillforge.analysis.build import analyze_env
    from skillforge.config import load_config

    bundle = json.loads((bundle_dir / "bundle.json").read_text())
    env = bundle["env"]
    if bool(bundle["dry_run"]) != dry_run:
        raise RuntimeError(f"bundle is a {'dry' if bundle['dry_run'] else 'real'} run; "
                           f"build was asked for {'dry' if dry_run else 'real'} runs")
    cfg = load_config(bundle_dir / "config.yaml")
    cfg.runtime.runs_dir = str(bundle_dir.resolve())  # analyze_env reads the ledger from here
    run_dir = bundle_dir / "test" / bundle["test_run_id"]
    forge_json = bundle_dir / "forge.json"
    res = analyze_env(cfg, env, run_dir, forge_json if forge_json.exists() else None,
                      dry_run=dry_run, out_dir=web_out)

    pre = res["prereg"]
    if not dry_run:
        if not pre.get("frozen"):
            res["warnings"].append("not preregistered on this machine (prereg/<env> missing)")
        elif pre.get("experiment_hash") != res["test_run"].get("experiment_hash"):
            res["warnings"].append("the test run's experiment hash differs from the frozen one")
        elif not pre.get("verifies_now"):
            res["warnings"].append("the preregistration does not verify against the code on this machine")

    rows = [json.loads(x) for x in (run_dir / "results.jsonl").read_text().splitlines() if x.strip()]
    ledger = econ.read_ledger(bundle_dir / _ledger_rel(dry_run), bundle["test_run_id"])
    c1 = res["economics"]["c1_label"]
    quality = quality_ratio(rows, c1) if c1 else {"ratio": None, "ci": [None, None]}
    row = headline(res, quality, solve_seconds(ledger))
    row["models"] = {"teacher": cfg.experiment.teacher_model, "student": cfg.experiment.student_model}
    u = bundle_dir / "upskill.json"
    row["upskill"] = json.loads(u.read_text()) if u.exists() else None
    # Raw scores per arm (instance order, then repeat). With a single test instance the bootstrap
    # over instances has nothing to resample, so these are the only honest view of the spread.
    row["scores"] = {}
    for r_ in sorted(rows, key=lambda x: (x["instance_id"], x["repeat"])):
        row["scores"].setdefault(r_["label"], []).append(None if r_.get("infra_error") else r_["score"])
    row["n_instances"] = res["bootstrap"]["n_instances"]
    if row["n_instances"] < 2:
        row["quality"] = {**quality, "ci": [None, None]}
        res["warnings"].append("only one test instance: no confidence intervals (a bootstrap over test "
                               "instances needs several), so differences between arms are descriptive only")
    return res, row


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def _usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"${x:.2f}" if abs(x) >= 1 else f"${x:.4f}"


def _num(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def _ci(ci: list[float | None], fmt=_num) -> str:
    return "n/a" if ci[0] is None or ci[1] is None else f"{fmt(ci[0])} to {fmt(ci[1])}"


def _secs(x: float | None) -> str:
    return "n/a" if not x else (f"{x / 60:.1f} min" if x >= 90 else f"{x:.0f} s")


def _break_even_text(be: dict[str, Any]) -> str:
    if be["status"] == "break_even":
        return f"{be['n_star']:,} correct results"
    return {"no_break_even": "no break-even", "undefined": "undefined",
            "unavailable": "unavailable"}.get(be["status"], be["status"])


def _criterion_text(row: dict[str, Any]) -> str:
    word = {True: "met", False: "not met", None: "undetermined"}[row["met"]]
    return f"{word} ({row['reason']})" if row["reason"] else word


def render_summary(results: dict[str, Any], rows: dict[str, dict[str, Any]], failed: dict[str, str],
                   missing: list[str], config_diffs: list[str] | None, dry_run: bool) -> str:
    L: list[str] = ["# SkillForge: summary of the four cases", ""]
    L.append(f"Generated {results['generated_at']} by `scripts/aggregate.py build`.")
    if dry_run:
        L += ["", "**DRY RUN: mock model, public stand-in seeds. These numbers check the pipeline "
                  "and mean nothing.**"]
    L += ["",
          f"**Success criterion:** C1 (Haiku with course and mentor, last snapshot) reaches "
          f"{QUALITY_MIN:.0%} or more of D's quality (expensive model, no course) at {COST_MAX:.0%} or "
          f"less of D's cost per correct result.",
          "",
          "## Final table",
          "",
          "| Case | C1 quality, % of D (95% CI) | C1 cost per correct, % of D | Time per solve, C1 vs D "
          "| Break-even | Criterion |",
          "|---|---|---|---|---|---|"]
    for env in CASES:
        if env in rows:
            r = rows[env]
            q = r["quality"]
            cost = (f"{_pct(r['cost_ratio'])} ({_usd(r['c1_per_correct'])} vs {_usd(r['d_per_correct'])})"
                    if r["cost_ratio"] is not None else
                    f"n/a ({_usd(r['c1_per_correct'])} vs {_usd(r['d_per_correct'])})")
            L.append(f"| {env} | {_pct(q['ratio'])} ({_ci(q['ci'], _pct)}"
                     f"{', 1 test instance' if r.get('n_instances', 2) < 2 else ''}) | {cost} | "
                     f"{_secs(r['c1_seconds'])} vs {_secs(r['d_seconds'])} | "
                     f"{_break_even_text(r['break_even'])} | {_criterion_text(r)} |")
        elif env in failed:
            L.append(f"| {env} | analysis failed | | | | undetermined |")
        else:
            L.append(f"| {env} | not delivered | | | | |")
    met = [e for e, r in rows.items() if r["met"] is True]
    L += ["",
          f"Criterion met in {len(met)} of {len(rows)} analyzed case(s)"
          + (f": {', '.join(met)}." if met else "."),
          "",
          "- Quality is the mean test score of C1 divided by D's, paired by test instance; the CI is a "
          "paired bootstrap over test instances.",
          "- Cost per correct result is an arm's total solve cost divided by its results at or above "
          "the case's `correct_threshold`.",
          "- Time is model time per solve (sum of API latency over the solve's calls), without sandbox "
          "evaluation.",
          "- The criterion is judged on point estimates. A difference between arms is only called "
          "higher or lower when its 95% CI excludes zero (see each case below).",
          ""]

    L += ["## Comparability", ""]
    if config_diffs is None:
        L.append("Fewer than two configs were available, so the shared experiment sections were not compared.")
    elif config_diffs:
        L.append("**The shared `experiment` sections differ between cases, so the rows above are not "
                 "directly comparable:**")
        L.append("")
        L += [f"- `{d}`" for d in config_diffs]
    else:
        L.append("The shared `experiment` sections of the delivered configs are identical.")
    L.append("")

    for env in CASES:
        if env not in results["envs"]:
            continue
        res, r = results["envs"][env], rows[env]
        pre, tr = res["prereg"], res["test_run"]
        L += [f"## {env}", ""]
        L.append(f"- Models: teacher, mentor and D `{r['models']['teacher']}`; student `{r['models']['student']}`.")
        L.append(f"- Test run `{tr['run_id']}`: {res['bootstrap']['n_instances']} test instance(s) x "
                 f"{tr.get('repeats')} repeat(s); `correct_threshold` {res['correct_threshold']}"
                 + (f" ({res['correct_threshold_note']})" if res.get("correct_threshold_note") else "") + ".")
        if pre.get("frozen"):
            L.append(f"- Preregistration: frozen {pre['created_at'][:10]} at commit "
                     f"`{(pre.get('git_head_at_freeze') or 'unknown')[:10]}`, experiment hash "
                     f"`{pre['experiment_hash'][:12]}`; "
                     + ("verifies now." if pre.get("verifies_now") else "**does not verify now.**"))
        else:
            L.append("- Preregistration: **not frozen on this machine.**")
        single = r.get("n_instances", 2) < 2
        L += ["",
              "| Arm | Model | Mean score (95% CI) | Scores, each instance x repeat | Valid | Correct "
              "| Cost per task | Cost per correct |",
              "|---|---|---|---|---|---|---|---|"]
        for a in res["arms"]:
            c = a.get("cost") or {}
            correct = f"{c['correct']} of {c['n']}" if c.get("correct_rate") is not None else "n/a"
            raw = ", ".join("error" if x is None else f"{x:g}" for x in r.get("scores", {}).get(a["label"], []))
            L.append(f"| {a['label']} | {a['model']} | {_num(a['mean'])} "
                     f"({'n/a' if single else _ci(a['ci'])}) | {raw} | "
                     f"{_pct(a['valid_rate'])} | {correct} | {_usd(c.get('per_task'))} | "
                     f"{_usd(c.get('per_correct'))} |")
        L.append("")
        for name, c in res["contrasts"].items():
            if single:
                L.append(f"- {name}: difference {_num(c['diff'])} (one test instance: no CI, no verdict).")
            else:
                L.append(f"- {name}: {c['verdict']}; difference {_num(c['diff'])} (95% CI {_ci(c['ci'])}).")
        ot = res["economics"]["one_time"]
        be = res["economics"]["break_even"]
        L.append(f"- One-time cost (forge): {_usd(ot['total']) if ot else 'n/a'}. Break-even: "
                 f"{_break_even_text(be)}" + (f" ({be['reason']})" if be.get("reason") else "") + ".")
        if r.get("upskill"):
            up = r["upskill"]
            L.append(f"- Arm U is Haiku + the skill built by {up.get('tool', 'an external tool')} "
                     f"(imported verbatim, {up.get('chars')} chars). Its one-time cost, "
                     f"{_usd(up.get('generation_cost_usd'))}, was "
                     + ("computed from the Claude Code transcripts at config prices"
                        if up.get("generation_cost_source") == "transcripts" else "reported by hand")
                     + " and is not in the ledger.")
        L.append(f"- Criterion: {_criterion_text(r)}.")
        for w in res["warnings"]:
            L.append(f"- Warning: {w}.")
        L.append("")

    if failed:
        L += ["## Analysis failed", ""] + [f"- {env}: {msg}" for env, msg in failed.items()] + [""]
    if missing:
        L += ["## Not delivered", "", ", ".join(missing) + ".", ""]
    return "\n".join(L)


def cmd_build(a: argparse.Namespace) -> int:
    dry = a.dry_run
    root = _bundle_root(a.results_dir, dry)
    web_out = Path(a.web_out).resolve() if a.web_out else REPO_ROOT / "web" / "public"
    summary_path = Path(a.summary) if a.summary else (
        REPO_ROOT / "runs" / "dry_run" / "summary.md" if dry else REPO_ROOT / "reports" / "summary.md")

    envs: dict[str, Any] = {}
    rows: dict[str, dict[str, Any]] = {}
    failed: dict[str, str] = {}
    missing: list[str] = []
    for env in CASES:
        d = root / env
        if not (d / "bundle.json").exists():
            missing.append(env)
            continue
        try:
            envs[env], rows[env] = analyze_bundle(d, dry, web_out)
        except Exception as e:  # one broken delivery must not hide the other cases
            failed[env] = f"{type(e).__name__}: {e}"
    if not envs and not failed:
        print(f"no bundles under {root}; run `scripts/aggregate.py pack --env <env>` first")
        return 1

    cfg_files = {env: root / env / "config.yaml" for env in list(envs) + list(failed)
                 if (root / env / "config.yaml").exists()}
    config_diffs = (compare_shared({env: _load_raw(p) for env, p in cfg_files.items()})
                    if len(cfg_files) >= 2 else None)

    from skillforge.prereg import ANALYSIS_PLAN

    models = [r["models"] for r in rows.values()]
    results = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry,
        "hypothesis": ("Can a frontier model transfer a complex capability to a cheap model so that the "
                       "cheap model solves new problems close to the frontier model's level, at a lower "
                       "cost per correct result?"),
        "models": models[0] if models else None,
        "analysis_plan": ANALYSIS_PLAN,
        "success_criterion": {"quality_min": QUALITY_MIN, "cost_max": COST_MAX},
        "envs": envs,
        "headline": rows,
        "shared_config_differences": config_diffs,
    }
    web_out.mkdir(parents=True, exist_ok=True)
    (web_out / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(render_summary(results, rows, failed, missing, config_diffs, dry))

    for env in CASES:
        if env in rows:
            r = rows[env]
            print(f"[{env}] quality {_pct(r['quality']['ratio'])} of D, cost per correct "
                  f"{_pct(r['cost_ratio'])} of D, criterion {_criterion_text(r)}")
            for w in envs[env]["warnings"]:
                print(f"  warning: {w}")
        elif env in failed:
            print(f"[{env}] ANALYSIS FAILED: {failed[env]}")
        else:
            print(f"[{env}] not delivered")
    if config_diffs:
        print("WARNING: shared experiment sections differ; see the Comparability section")
    print(f"wrote {web_out / 'results.json'}\nwrote {summary_path}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check-configs", help="compare the shared experiment sections of the case configs")
    p.add_argument("files", nargs="*", help="default: config.<env>.yaml (or results/<env>/config.yaml) + --base")
    p.add_argument("--base", default=str(REPO_ROOT / "config.pilot.yaml"),
                   help="the file every case config is a copy of (compared when no files are given)")
    p.add_argument("--results-dir", default=str(REPO_ROOT / "results"))
    p.set_defaults(fn=cmd_check_configs)

    p = sub.add_parser("pack", help="bundle one case's test run for delivery (uses $SKILLFORGE_CONFIG)")
    p.add_argument("--env", required=True, choices=CASES)
    p.add_argument("--dry-run", action="store_true", help="pack the latest dry run into runs/dry_run/results/")
    p.add_argument("--test-run", help="test run id (default: the latest for this env)")
    p.add_argument("--results-dir", help="default: results/ (dry run: runs/dry_run/results/)")
    p.set_defaults(fn=cmd_pack)

    p = sub.add_parser("build", help="analyze every delivered case; write results.json and the summary")
    p.add_argument("--dry-run", action="store_true", help="use dry-run bundles; the summary stays in runs/dry_run/")
    p.add_argument("--results-dir", help="default: results/ (dry run: runs/dry_run/results/)")
    p.add_argument("--summary", help="default: reports/summary.md (dry run: runs/dry_run/summary.md)")
    p.add_argument("--web-out", help="where results.json and replays/ go (default: web/public)")
    p.set_defaults(fn=cmd_build)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
