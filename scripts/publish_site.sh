#!/usr/bin/env bash
# Publish the demo site from the real test runs on main.
#
#   ./scripts/publish_site.sh
#
# 1. Fetches origin and checks out origin/main in a temporary git worktree (your branch and
#    working tree are not touched).
# 2. Builds web/public/results.json from the latest REAL test run of every env that has one in
#    results/<env>/test/*. Envs without a real run are skipped. Dry-run data is never included.
# 3. npm ci && npm run build in web/.
# 4. Links web/out to the Vercel project and deploys it to production.
# 5. Prints the published envs and the live URL.
#
# Needs: git, uv, npm, and a Vercel login on this machine (npx vercel login).
set -euo pipefail

PROJECT="${VERCEL_PROJECT:-skillforge-demo}"
REPO="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
WT="$(mktemp -d "${TMPDIR:-/tmp}/skillforge-site.XXXXXX")"
STEP="start"

cleanup() {
  code=$?
  git -C "$REPO" worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"
  if [ "$code" -ne 0 ]; then
    echo >&2
    echo "publish_site: FAILED at step: $STEP (exit $code). Nothing after this step was done." >&2
  fi
  exit "$code"
}
trap cleanup EXIT

step() { STEP="$1"; echo; echo "== $1"; }

# vercel prints a bare URL in a terminal and a JSON document when its output is captured.
live_url() {
  python3 -c '
import json, re, sys
out = sys.stdin.read()
try:
    d = json.loads(out)["deployment"]
    print(d.get("productionUrl") or d["url"])
except Exception:
    urls = re.findall(r"https://\S+", out)
    print(urls[-1] if urls else "")
'
}

step "1/5 fetch origin and check out origin/main in a temporary worktree"
git -C "$REPO" fetch origin
git -C "$REPO" worktree add --detach "$WT" origin/main >/dev/null
echo "origin/main @ $(git -C "$WT" rev-parse --short HEAD) in $WT"

step "2/5 build web/public/results.json from the real test runs"
cd "$WT"
rm -rf web/public/results.json web/public/replays
uv run --quiet python - <<'PY'
"""Per env: latest real run in results/<env>/test/*, analysed with the config saved with the run.

A saved config can be older than the current schema: env blocks it does not have are filled
from config.pilot.yaml, in memory only. No file in the repo is changed.
"""
import json
import sys
from pathlib import Path

import yaml

from skillforge.analysis import build as B
from skillforge.config import Config
from skillforge.envs import ENV_NAMES

pilot = yaml.safe_load(Path("config.pilot.yaml").read_text())
merged, published, skipped = None, [], []
for env in ENV_NAMES:
    base = Path("results") / env
    real = []
    for run_json in sorted(base.glob("test/*/run.json")):
        meta = json.loads(run_json.read_text())
        if meta.get("env") == env and meta.get("dry_run") is False and (run_json.parent / "results.jsonl").exists():
            real.append(run_json.parent)
    if not real:
        skipped.append(env)
        continue
    cfg_file = base / "config.yaml"
    if not cfg_file.exists():
        sys.exit(f"{env}: real run {real[-1].name} found, but {cfg_file} (the config saved with the run) is missing")
    raw = yaml.safe_load(cfg_file.read_text())
    for name, block in pilot["experiment"]["envs"].items():
        raw["experiment"]["envs"].setdefault(name, block)
    raw.setdefault("runtime", {})["runs_dir"] = str(base)
    cfg = Config.model_validate(raw)
    out = json.loads(B.build(cfg, dry_run=False, envs=(env,)).read_text())
    block = out["envs"].get(env)
    if block is None:
        sys.exit(f"{env}: the analysis found no real test run in {base}/test")
    if out["dry_run"] or block["dry_run"]:
        sys.exit(f"{env}: the analysis marked the data as a dry run; refusing to publish it")
    if merged is None:
        merged = out
    merged["envs"][env] = block
    published.append(f"{env} (run {block['test_run']['run_id']})")

if not published:
    sys.exit("no env has a real test run in results/<env>/test/*; nothing to publish")
merged["dry_run"] = False
(B.WEB_PUBLIC / "results.json").write_text(json.dumps(merged, indent=1) + "\n")
Path("published_envs.txt").write_text("\n".join(published) + "\n")
print("published:", ", ".join(published))
print("skipped (no real run):", ", ".join(skipped) or "none")
PY
PUBLISHED="$(cat "$WT/published_envs.txt")"

step "3/5 npm ci && npm run build"
cd "$WT/web"
npm ci
npm run build
test -f out/index.html && test -f out/results.json

step "4/5 deploy web/out to Vercel project $PROJECT (production)"
cd "$WT/web/out"
npx vercel link --yes --project "$PROJECT"
DEPLOY_OUT="$(npx vercel deploy --prod --yes)"
URL="$(printf '%s' "$DEPLOY_OUT" | live_url)"
test -n "$URL"

step "5/5 done"
echo "Published envs:"
echo "$PUBLISHED" | sed 's/^/  /'
echo "Live URL: $URL"
