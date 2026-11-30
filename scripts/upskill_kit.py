"""Arm U: let HKUDS UpSkill (https://github.com/HKUDS/UpSkill) build its own skill for one env,
then bring that skill into the test as "Haiku + UpSkill".

UpSkill runs inside Claude Code, not inside this harness, so this script only builds the bridge:

    uv run python scripts/upskill_kit.py make                 # 1. task folders for the practice rooms
    #  ... run UpSkill in those folders (see the README.md that `make` writes) ...
    uv run python scripts/upskill_kit.py audit <transcripts>  # 2. did any session read what it must not?
    uv run python scripts/upskill_kit.py import <skill dirs>  # 3. skill -> contexts/<env>/U/context.md

Rules that keep the comparison clean:
  - UpSkill sees practice rooms only, the same ones the SkillForge mentor rounds use
    (experiment.forge.round_instances), and is scored on dev seeds only (`verify`).
  - Do all of this BEFORE `prereg/freeze.py`: the hidden test seed does not exist yet, so no
    session can read it.
  - The skill is imported verbatim. SkillForge's teacher and mentor never see it, and UpSkill
    never sees SkillForge's course.
  - UpSkill's own API spend is outside runs/calls.jsonl. `cost` prices it from the Claude Code
    transcripts and writes cost_log.json; pass that to `import --cost-log`.

Uses $SKILLFORGE_CONFIG like every other command.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_KIT = Path.home() / "upskill-kit"
# What the student is asked in each room. UpSkill reuses it for the Teacher and for validation, and
# ignores prompts under 30 characters, so it states the pass condition in full.
TASK_PROMPT = ("Read TASK.md in this folder and complete the task it describes. Run ./verify.sh to "
               "check your policy; the task is complete only when it prints PASS.")
# A session that touches any of these has seen material the arms must not see.
FORBIDDEN = ("reference_policy", "test_seeds", "runs/practice", "runs/forge", "runs/test",
             "/contexts/", "b_docs_corpus")


def _env_and_cfg(env_name: str):
    from skillforge.config import load_config
    from skillforge.envs import make_env

    cfg = load_config()
    return make_env(env_name, cfg), cfg


def _threshold(cfg, env_name: str) -> float:
    t = getattr(cfg.experiment.envs, env_name).correct_threshold
    if t is None:
        raise SystemExit(f"set experiment.envs.{env_name}.correct_threshold first")
    return t


# --------------------------------------------------------------------------- make


def task_md(env, cfg, inst, threshold: float) -> str:
    imports = ", ".join(cfg.experiment.sandbox.allowed_imports)
    return (
        "You write a Python policy for a simulated environment. You never act step by step: you "
        "write a `Policy` class, and the environment runs it.\n\n"
        "## What to do\n"
        "- Write the complete policy to `policy.py` in this folder (it must define `class Policy`).\n"
        "- Run `./verify.sh` to score it on development seeds. It prints the score and any error and "
        f"exits 0 only when the policy is valid and scores at least {threshold:g}.\n"
        "- Work only inside this folder. Do not read or search files outside it.\n"
        f"- The policy runs in a sandbox with no file, network or process access. Allowed imports: "
        f"{imports}, and the environment API module named in the docs. A crash, timeout, illegal "
        "action or disallowed import scores 0.\n\n"
        "## Environment API\n" + env.api_docs().strip() + "\n\n" + env.task_spec(inst).strip() + "\n"
    )


def verify_sh(env_name: str, instance_id: str, cfg_file: Path) -> str:
    q = shlex.quote
    return (
        "#!/usr/bin/env bash\n"
        "# Scores ./policy.py on development seeds. Exit 0 = valid and at or above the threshold.\n"
        f"export SKILLFORGE_CONFIG={q(str(cfg_file))}\n"
        f"exec {q(sys.executable)} {q(str(REPO_ROOT / 'scripts' / 'upskill_kit.py'))} verify "
        f"--env {q(env_name)} --instance {q(instance_id)} --policy \"$(dirname \"$0\")/policy.py\"\n"
    )


def kit_readme(env_name: str, dirs: list[Path], teacher: str, student: str, threshold: float) -> str:
    listing = "\n".join(f"    {d}" for d in dirs)
    prompt = TASK_PROMPT
    return f"""# UpSkill kit: {env_name}

One folder per practice room. Each has TASK.md (what the solver is told, the same task text and
API docs the harness gives every arm) and verify.sh (dev-seed score; exit 0 at {threshold:g} or more).
The steps below were checked against UpSkill's cc-integration scripts (upskill-build.sh).

## 1. Install UpSkill and set the roles

    git clone https://github.com/HKUDS/UpSkill && cd UpSkill/cc-integration && bash install.sh
    cp hooks/save-session.sh ~/.claude/hooks/     # the local installer skips this file

In ~/.claude/upskill.conf (the template ships with other models):

    UPSKILL_TEACHER="{teacher}"
    UPSKILL_STUDENT="{student}"

## 2. In each room folder

{listing}

    cd <folder>
    bash ~/.claude/hooks/configure-project.sh          # hooks must exist before the session starts
    claude --model {student}
    > {prompt}
    (let it finish without hints, then /exit: the SessionEnd hook saves the session)

    CC_TIMEOUT=1800 bash ~/.claude/hooks/upskill-build.sh "{prompt}" \
        ~/.claude/upskill-store/.building/sessions/latest/session.log {env_name}

That last command is the pipeline `/upskill-build` runs (Teacher solves, Teacher writes the
skill, Student retries with it, up to 3 rounds), started from the terminal so a long build is
not cut by Claude Code's own command timeout. A validated skill lands in
~/.claude/upskill-store/{env_name}/skill_<timestamp>/SKILL.md. A skill that fails all 3 rounds is
discarded by UpSkill: do not rescue it by hand. If no room yields a skill, that is the result.

## 3. Back in the skillforge repo

    uv run python scripts/upskill_kit.py audit ~/.claude/projects
    uv run python scripts/upskill_kit.py import ~/.claude/upskill-store/{env_name}/skill_* --cost-usd <spend>

Then freeze and run (`./scripts/run_overcooked.sh`).

## Rules

1. Only these folders. No other task, no hand-written hints, no edits to the skill.
2. Teacher {teacher}, Student {student}: the same two models SkillForge uses.
3. Finish before `prereg/freeze.py`, so the hidden test room does not exist yet.
4. Log what UpSkill spent with `upskill_kit.py cost` (reads the session transcripts) and pass the
   log to `import --cost-log` (or a console figure to `--cost-usd`).
"""


def cmd_make(a: argparse.Namespace) -> int:
    from skillforge.config import config_path

    env, cfg = _env_and_cfg(a.env)
    threshold = _threshold(cfg, a.env)
    if (REPO_ROOT / "prereg" / a.env / "test_seeds.json").exists():
        print("WARNING: prereg is already frozen, so the hidden test seed exists on this disk while "
              "UpSkill runs. The clean order is UpSkill first, freeze second.")
    kit = Path(a.out).expanduser().resolve() / a.env
    if kit.exists():
        print(f"refused: {kit} already exists")
        return 1
    if REPO_ROOT in kit.parents:
        print("refused: put the kit outside the repo, so sessions do not start next to the env's code")
        return 1
    insts = env.practice_instances()
    chosen = [insts[i] for i in cfg.experiment.forge.round_instances[a.env]]
    cfg_file = config_path().resolve()
    deny = [f"Read(/{REPO_ROOT}/**)", f"Edit(/{REPO_ROOT}/**)"]  # //abs/path = absolute, in Claude Code rules
    dirs = []
    for inst in chosen:
        d = kit / inst.instance_id
        (d / ".claude").mkdir(parents=True)
        (d / "TASK.md").write_text(task_md(env, cfg, inst, threshold))
        v = d / "verify.sh"
        v.write_text(verify_sh(a.env, inst.instance_id, cfg_file))
        v.chmod(0o755)
        (d / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"deny": deny}}, indent=2) + "\n")
        (d / ".gitignore").write_text("verify_log.jsonl\n")
        try:  # UpSkill builds in a git worktree
            for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.name=upskill-kit", "-c", "user.email=kit@localhost",
                         "commit", "-q", "-m", "task"]):
                subprocess.run(cmd, cwd=d, check=True, capture_output=True, timeout=30)
        except Exception as e:
            print(f"  note: could not git-init {d} ({e}); run `git init && git add -A && git commit -m task` there")
        dirs.append(d)
    (kit / "README.md").write_text(kit_readme(a.env, dirs, cfg.experiment.teacher_model,
                                              cfg.experiment.student_model, threshold))
    print(f"wrote {len(dirs)} task folder(s) under {kit}\nnext: {kit / 'README.md'}")
    return 0


# --------------------------------------------------------------------------- verify


def cmd_verify(a: argparse.Namespace) -> int:
    policy = Path(a.policy)
    log = policy.parent / "verify_log.jsonl"

    def finish(score: float, valid: bool, ok: bool, **extra) -> int:
        rec = {"ts": datetime.now(timezone.utc).isoformat(), "instance": a.instance, "score": score,
               "valid": valid, "passed": ok, **extra}
        try:
            with open(log, "a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass
        return 0 if ok else 1

    if not policy.exists():
        print("policy.py not found: write the policy to policy.py first")
        return finish(0.0, False, False, error="no policy.py")
    env, cfg = _env_and_cfg(a.env)
    threshold = _threshold(cfg, a.env)
    inst = next((i for i in env.practice_instances() if i.instance_id == a.instance), None)
    if inst is None:
        print(f"unknown practice instance {a.instance}")
        return 2
    code = policy.read_text()
    ev = env.dev_evaluate(code, inst)
    out = ev.model_dump(exclude={"trajectory"})
    ok = bool(ev.valid) and ev.score >= threshold
    print(json.dumps(out, indent=1, default=str))
    print(f"\nscore {ev.score:g} (need {threshold:g}): {'PASS' if ok else 'FAIL'}")
    return finish(ev.score, bool(ev.valid), ok, error_kind=ev.error_kind,
                  policy_sha256=hashlib.sha256(code.encode()).hexdigest())


# --------------------------------------------------------------------------- audit


def cmd_audit(a: argparse.Namespace) -> int:
    """Scan session transcripts (or any files) for signs that a session read forbidden material."""
    files: list[Path] = []
    for raw in a.paths:
        p = Path(raw).expanduser()
        files += sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p]
    scoped = [f for f in files if not a.only or a.only in str(f)]
    hits = 0
    for f in scoped:
        try:
            text = f.read_text(errors="ignore")
        except OSError:
            continue
        found = {n: text.count(n) for n in FORBIDDEN if n in text}
        if found:
            hits += 1
            print(f"{f}: " + ", ".join(f"{n} x{c}" for n, c in found.items()))
    print(f"scanned {len(scoped)} file(s); {hits} mention forbidden material ({', '.join(FORBIDDEN)})")
    if hits:
        print("Open those files and check what was read. If a session saw the reference policy or "
              "SkillForge's own outputs, discard the skill built from it.")
    return 1 if hits else 0


# --------------------------------------------------------------------------- cost


def _scoped_files(paths: list[str], only: str, suffix: str = "") -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser()
        files += sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p]
    return [f for f in files if (not only or only in str(f)) and str(f).endswith(suffix)]


def transcript_calls(files: list[Path], since: str | None = None) -> list[dict]:
    """One record per API response found in Claude Code transcripts (.jsonl).

    A response is written once per content block and again when a session is resumed, always with
    the same message id, so calls are deduplicated by that id across all files.
    """
    calls: dict[str, dict] = {}
    for f in files:
        try:
            lines = f.read_text(errors="ignore").splitlines()
        except OSError:
            continue
        for n, line in enumerate(lines):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") if isinstance(rec, dict) else None
            if not isinstance(msg, dict) or rec.get("type") != "assistant":
                continue
            u, model = msg.get("usage"), msg.get("model")
            if not isinstance(u, dict) or not model or model.startswith("<"):  # "<synthetic>" = no API call
                continue
            ts = rec.get("timestamp") or ""
            if since and ts and ts < since:
                continue
            call = {
                "session": rec.get("cwd") or f.parent.name, "model": model, "ts": ts,
                "input_tokens": int(u.get("input_tokens") or 0),
                "output_tokens": int(u.get("output_tokens") or 0),
                "cache_creation_input_tokens": int(u.get("cache_creation_input_tokens") or 0),
                "cache_read_input_tokens": int(u.get("cache_read_input_tokens") or 0),
                "cache_1h_tokens": int((u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0),
            }
            key = msg.get("id") or f"{f}:{n}"
            old = calls.get(key)
            if old is None or call["output_tokens"] >= old["output_tokens"]:  # later blocks carry the final count
                calls[key] = {**call, "session": old["session"] if old else call["session"]}
    return list(calls.values())


TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def price_calls(calls: list[dict], pricing: dict) -> dict:
    """Totals per session and model at config prices. Models without a full price are left unpriced."""
    from skillforge.llm.pricing import compute_cost

    rows: dict[tuple[str, str], dict] = {}
    for c in calls:
        row = rows.setdefault((c["session"], c["model"]), {
            "session": c["session"], "model": c["model"], "calls": 0, **{k: 0 for k in TOKEN_FIELDS},
            "cache_1h_tokens": 0, "usd": 0.0})
        row["calls"] += 1
        for k in (*TOKEN_FIELDS, "cache_1h_tokens"):
            row[k] += c[k]
        price = pricing.get(c["model"])
        if price is None or price.missing() or row["usd"] is None:
            row["usd"] = None
            continue
        usd = compute_cost(price, **{k: c[k] for k in TOKEN_FIELDS})
        if c["cache_1h_tokens"]:  # 1-hour cache writes bill at 2 x input; the config holds the 5-minute rate
            prompt = c["input_tokens"] + c["cache_creation_input_tokens"] + c["cache_read_input_tokens"]
            long = price.long_context_threshold is not None and prompt > price.long_context_threshold
            inp, cw = (price.long_input, price.long_cache_write) if long else (price.input, price.cache_write)
            usd += c["cache_1h_tokens"] * (2 * inp - cw) / 1_000_000
        row["usd"] += usd
    out = sorted(rows.values(), key=lambda r: (r["session"], r["model"]))
    by_model: dict[str, float | None] = {}
    for r in out:
        prev = by_model.get(r["model"], 0.0)
        by_model[r["model"]] = None if r["usd"] is None or prev is None else prev + r["usd"]
    unpriced = sorted(m for m, v in by_model.items() if v is None)
    return {"rows": out, "by_model_usd": by_model, "unpriced_models": unpriced, "n_calls": len(calls),
            "total_usd": sum(v for v in by_model.values() if v is not None)}


def cmd_cost(a: argparse.Namespace) -> int:
    """Price the UpSkill sessions from their Claude Code transcripts and write a cost log."""
    from skillforge.config import load_config

    cfg = load_config()
    files = _scoped_files(a.paths, a.only, ".jsonl")
    res = price_calls(transcript_calls(files, a.since), cfg.pricing)
    for r in res["rows"]:
        usd = "   no price" if r["usd"] is None else f"{r['usd']:10.4f}"
        print(f"{usd} USD  {r['calls']:4d} calls  in {r['input_tokens']:>8} out {r['output_tokens']:>8} "
              f"cache-write {r['cache_creation_input_tokens']:>8} cache-read {r['cache_read_input_tokens']:>9}  "
              f"{r['model']}  {r['session']}")
    print(f"\n{len(files)} transcript(s), {res['n_calls']} API call(s). Total: {res['total_usd']:.4f} USD")
    if res["unpriced_models"]:
        print(f"WARNING: no config price for {', '.join(res['unpriced_models'])}; their calls are NOT in the total.")
    if not res["n_calls"]:
        print("no calls found: check the path and --only")
        return 1
    out = Path(a.out).expanduser() if a.out else DEFAULT_KIT / a.env / "cost_log.json"
    log = {"written_at": datetime.now(timezone.utc).isoformat(), "paths": a.paths, "only": a.only,
           "since": a.since, "n_transcripts": len(files),
           "method": "token usage in Claude Code transcripts x config prices; calls deduplicated by message id",
           **res}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(log, indent=2) + "\n")
    print(f"wrote {out}\nnext: upskill_kit.py import <skill folder> --cost-log {out}")
    return 0


# --------------------------------------------------------------------------- import


def reference_overlap(text: str, env_name: str) -> int:
    """How many distinctive lines of the env's hidden reference policy appear in `text`."""
    ref = REPO_ROOT / "skillforge" / "envs" / env_name / "reference_policy.py"
    if not ref.exists():
        return 0
    lines = {ln.strip() for ln in ref.read_text().splitlines() if len(ln.strip()) >= 30}
    return sum(1 for ln in lines if ln in text)


def cmd_import(a: argparse.Namespace) -> int:
    from skillforge.config import load_config

    cfg = load_config()
    dest = REPO_ROOT / "contexts" / a.env / "U"
    cost_usd, cost_source = a.cost_usd, "by hand"
    cost_note = "reported by hand from the provider console; not in runs/calls.jsonl"
    cost_log = None
    if a.cost_log:
        if a.cost_usd is not None:
            print("refused: give --cost-usd or --cost-log, not both")
            return 1
        cost_log = json.loads(Path(a.cost_log).expanduser().read_text())
        cost_usd, cost_source = cost_log["total_usd"], "transcripts"
        cost_note = ("computed by `upskill_kit.py cost` from Claude Code transcripts at config prices; "
                     "not in runs/calls.jsonl")
        if cost_log.get("unpriced_models"):
            cost_note += f"; EXCLUDES calls to {', '.join(cost_log['unpriced_models'])} (no price)"
            print(f"WARNING: the cost log has unpriced models ({', '.join(cost_log['unpriced_models'])}); "
                  "the recorded cost is a lower bound.")
    if (dest / "context.md").exists() and not a.force:
        print(f"refused: {dest / 'context.md'} exists (use --force only before freezing)")
        return 1
    if (REPO_ROOT / "prereg" / a.env / "MANIFEST.sha256").exists():
        print("WARNING: prereg is already frozen; the skill should be fixed before the freeze.")
    parts: list[str] = []
    sources: list[dict] = []
    for raw in a.paths:
        p = Path(raw).expanduser().resolve()
        files = sorted(f for f in p.rglob("*.md") if f.is_file()) if p.is_dir() else [p]
        if not files:
            print(f"refused: no .md files in {p}")
            return 1
        for f in files:
            body = f.read_text().strip()
            name = f"{p.name}/{f.relative_to(p)}" if p.is_dir() else f.name
            parts.append(f"### {name}\n\n{body}")
            sources.append({"file": str(f), "sha256": hashlib.sha256(f.read_bytes()).hexdigest(), "chars": len(body)})
    text = "\n\n".join(parts) + "\n"
    overlap = reference_overlap(text, a.env)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "context.md").write_text(text)
    manifest = {
        "tool": "HKUDS UpSkill", "imported_at": datetime.now(timezone.utc).isoformat(),
        "teacher_model": cfg.experiment.teacher_model, "student_model": cfg.experiment.student_model,
        "sources": sources, "context_sha256": hashlib.sha256(text.encode()).hexdigest(), "chars": len(text),
        "generation_cost_usd": cost_usd,
        "generation_cost_source": cost_source,
        "generation_cost_note": cost_note,
        "generation_cost_by_model_usd": cost_log["by_model_usd"] if cost_log else None,
        "generation_cost_calls": cost_log["n_calls"] if cost_log else None,
        "reference_policy_lines_found": overlap, "edited_by_hand": False,
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"imported {len(sources)} file(s), {len(text)} chars -> {dest / 'context.md'}")
    if cost_usd is None:
        print("note: no --cost-usd or --cost-log given; UpSkill's one-time cost will be reported as unknown")
    if overlap >= 5:
        print(f"WARNING: {overlap} lines of the env's reference policy appear in the skill. A session "
              "read it; this skill is contaminated and should not be used.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("make", help="write one task folder per practice room, outside the repo")
    p.add_argument("--env", default="overcooked")
    p.add_argument("--out", default=str(DEFAULT_KIT), help=f"default: {DEFAULT_KIT}")
    p.set_defaults(fn=cmd_make)

    p = sub.add_parser("verify", help="(called by verify.sh) score policy.py on dev seeds")
    p.add_argument("--env", default="overcooked")
    p.add_argument("--instance", required=True)
    p.add_argument("--policy", required=True)
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("audit", help="scan session transcripts for reads of forbidden material")
    p.add_argument("paths", nargs="+", help="e.g. ~/.claude/projects")
    p.add_argument("--only", default="upskill", help="only files whose path contains this (default: upskill, which "
                   "covers the kit folders and UpSkill's /tmp worktrees; '' = all)")
    p.set_defaults(fn=cmd_audit)

    p = sub.add_parser("cost", help="price the UpSkill sessions from their transcripts; writes cost_log.json")
    p.add_argument("paths", nargs="*", default=[str(Path.home() / ".claude" / "projects")],
                   help="default: ~/.claude/projects")
    p.add_argument("--env", default="overcooked")
    p.add_argument("--only", default="upskill", help="only transcripts whose path contains this (default: upskill)")
    p.add_argument("--since", default=None, help="ignore calls before this UTC time, e.g. 2026-11-30T18:00")
    p.add_argument("--out", default=None, help=f"default: {DEFAULT_KIT}/<env>/cost_log.json")
    p.set_defaults(fn=cmd_cost)

    p = sub.add_parser("import", help="copy UpSkill's validated skill(s) into contexts/<env>/U/")
    p.add_argument("paths", nargs="+", help="skill folder(s) or .md file(s) from ~/.claude/upskill-store")
    p.add_argument("--env", default="overcooked")
    p.add_argument("--cost-usd", type=float, default=None, help="what UpSkill spent building the skill")
    p.add_argument("--cost-log", default=None, help="cost_log.json written by `cost` (instead of --cost-usd)")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_import)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
