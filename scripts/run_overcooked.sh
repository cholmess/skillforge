#!/usr/bin/env bash
# Overcooked, end to end, with real API calls (config.overcooked.yaml, cap runtime.max_usd).
# Safe to re-run: finished steps (freeze, forge) are skipped.
#
#   export ANTHROPIC_API_KEY=...
#   ./scripts/run_overcooked.sh
set -euo pipefail
cd "$(dirname "$0")/.."
export SKILLFORGE_CONFIG=config.overcooked.yaml
: "${ANTHROPIC_API_KEY:?export ANTHROPIC_API_KEY first}"

step() { printf '\n==== %s ====\n' "$*"; }

step "1/7 install"
uv sync

if grep -Eq '^ *arms:.*\bU\b' "$SKILLFORGE_CONFIG" && [ ! -e contexts/overcooked/U/context.md ]; then
  cat >&2 <<'MSG'
Arm U (Haiku + UpSkill) has no skill yet. Build it BEFORE freezing:
  uv run python scripts/upskill_kit.py make      # then follow ~/upskill-kit/overcooked/README.md
  uv run python scripts/upskill_kit.py import <skill folder> --cost-usd <spend>
MSG
  exit 1
fi

step "2/7 dry run (mock model, no cost)"
uv run python -m skillforge.harness.run_test --env overcooked --dry-run

step "3/7 preregistration"
if uv run python prereg/freeze.py --env overcooked --verify; then
  echo "already frozen and verifies"
else
  if [ -e prereg/overcooked/MANIFEST.sha256 ]; then
    echo "prereg/overcooked exists but no longer matches the config or code. Stop: decide by hand." >&2
    exit 1
  fi
  git add config.overcooked.yaml scripts tests/test_aggregate.py tests/test_upskill_arm.py skillforge contexts/overcooked/U
  git commit -m "[overcooked] config, arm U (UpSkill), aggregate script" || true
  uv run python prereg/freeze.py --env overcooked
  git add prereg/overcooked
  git commit -m "[overcooked] prereg frozen"
fi

step "4/7 forge: teacher writes skill v1, mentor rewrites it to v5 (spends money)"
if [ -e contexts/overcooked/C1/v5/SKILL.md ]; then
  echo "skill v5 already exists; skipping the forge"
else
  uv run python -m skillforge.forge.run_forge --env overcooked
fi

step "5/7 test: arms A, C0, C1 (v1, v3, v5), U, D on the hidden room (spends money)"
uv run python -m skillforge.harness.run_test --env overcooked

step "6/7 pack"
uv run python scripts/aggregate.py pack --env overcooked

step "7/7 summary"
uv run python scripts/aggregate.py build
echo
echo "Results: reports/summary.md"
