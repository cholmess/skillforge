# Phase 6: analysis and web report

Date: 2026-11-21 · Branch: `phase-0-verify` · `uv run pytest`: **152 passed** (about 3 min; 14 new) · `next build`: clean (type-checked, static export).

## Analysis (`skillforge/analysis/`, now included in the preregistration hash)

| File | Role |
|---|---|
| `stats.py` | Paired bootstrap. Unit = test instance (mean over repeats). One set of 10,000 resamples (fixed seed) is shared by every arm and contrast, so contrasts are paired and reproducible. |
| `economics.py` | Costs from `runs/calls.jsonl` **per call** (calls without a logged cost are priced from their tokens, so Haiku's tier applies per prompt), one-time cost, cost per correct result, break-even. |
| `build.py` | `uv run python -m skillforge.analysis.build [--dry-run]` → `web/public/results.json` + `web/public/replays/<env>/<instance>/<arm>.json`. |

**Per env:**
- mean score per arm with 95% CI;
- the four preregistered contrasts (C1−A, C1−C0, C1−B_docs, C1−D), with C1 = its last snapshot;
- a **noise check**: C1@v1 vs C0. Both use the same context, so their CI should include 0;
- the learning curve over C1's snapshots;
- costs, cost per correct result, break-even;
- preregistration info: experiment hash, manifest sha256, commit at freeze, and whether it still verifies.

**Wording rule from the spec, in code:**
- A contrast's verdict says "higher" or "lower" only when its 95% CI excludes 0; otherwise it says "no detectable difference".
- The word "superior" never appears (a test checks this).
- The web app shows only these verdicts.

**Break-even, made precise** (in `ANALYSIS_PLAN`, preregistered). The quality condition is built in by measuring on cost per *correct* result:
- C0 = every call of the forge run: teacher, mentor, C0/C1 practice rounds, gates;
- C_F = D's cost per correct result;
- C_H = C1's (last snapshot) cost per correct result;
- N* = ⌈C0 / (C_F − C_H)⌉ correct results, with totals at 100 / 1,000 / 10,000;
- **no break-even** if C1 never reaches the threshold or C_H ≥ C_F.

Per-task costs are reported too.

**Honest failure modes:**
- Unpriced calls or missing ledger records make costs **unavailable**, never $0.
- Results with infrastructure errors are excluded and counted in a warning.
- Instances missing for some arm are dropped from the paired stats, with a warning.
- A dry run without `correct_threshold` uses a flagged placeholder.

## Web (`web/`, Next.js 15.5 App Router, static export)

No backend. The pages fetch `/results.json` and the replay JSON at runtime, so new results need no rebuild. Charts are plain SVG and canvas (no chart library). Light and dark themes follow the system.

- **Overview:**
  - the hypothesis and an arms table;
  - a preregistration card (hashes and commit, and whether it verifies now) or a "Not preregistered" warning;
  - headline cards (gap to frontier, uplift);
  - score by arm with CIs;
  - contrasts with CIs and verdicts;
  - the learning curve.
- **Replays:**
  - pick an env and a test instance;
  - Overcooked: three synchronized canvases (Fable cold, Haiku + final skill, Haiku cold) with play/pause/step/scrub, soups delivered, held items and pot states;
  - job-shop: Gantt charts of the realized schedule with setups, breakdowns, late jobs, and WT vs EDD vs the reference.
- **Economics:**
  - score by arm;
  - a cost table (per task, per correct);
  - C0 by role, C_F vs C_H, N*;
  - a break-even chart (log–log, crossing marked) with the 100 / 1k / 10k table.

A **dry-run banner** is shown whenever the data comes from mock runs.

## Verified

- **Statistics on synthetic data:**
  - a consistent +1 difference gives CI [1, 1] and "higher";
  - alternating differences give "no detectable difference";
  - pairing removes instance spread;
  - CIs are reproducible.
- **Costs:**
  - per-call pricing applies the tier boundary correctly;
  - missing prices or missing ledger records give "unavailable", not $0.
- **Break-even:** all five outcomes (break-even, never correct, not cheaper, Fable never correct, prices missing).
- **End to end:**
  - `analyze_env` on a synthetic 6-instance run with prices: means, contrasts, noise check, curve, N*, replay copies;
  - `build` with a real freeze reads `frozen.json` and the manifest but **never** the hidden seeds file (spy test). The Phase 1 static isolation check also caught a comment naming that file, which I reworded.
- **In the browser** (served static export):
  - all three pages render without console errors;
  - the Overcooked replay plays and stays in sync;
  - the job-shop Gantt renders;
  - with synthetic priced data, the headline cards follow the CI rule and the break-even chart shows N* = 26.

## Problems found and fixed

1. **Missing costs showed as $0.** If the ledger had no records for a run, costs summed to $0 and break-even came out "no break-even". Now any result without ledger records makes costs unavailable, with a warning. Found while preparing the synthetic view, now tested.
2. **The break-even chart hid the crossing.** On a linear cost axis both lines hug $0 where N* usually lies. It's now log–log.
3. **A default argument was bound at import time** in `prereg_info`, which made tests unable to point it at a temporary freeze.

## Changes from the spec

- **Break-even uses cost per correct result** (C_F, C_H), as above. That's how "no break-even if the quality threshold is not met" becomes measurable. Per-task costs are still reported.
- **A noise-check contrast** (C1@v1 vs C0) was added to the preregistered plan.
- **The replay view for job-shop is a Gantt chart**: the spec's canvas grid describes Overcooked.
- **Generated web data is git-ignored** (`web/public/results.json`, `web/public/replays/`), so dry-run numbers never get deployed by accident. Remove those two lines from `.gitignore` when publishing real results.

## Deploying

Vercel: create a project with **root directory `web`** (framework: Next.js). The static export lands in `web/out`. Then:
1. run the real test;
2. run `uv run python -m skillforge.analysis.build`;
3. commit `web/public/results.json` and `web/public/replays/`;
4. push.

## What's left (your steps)

The harness is complete. In order:
1. Fill in `pricing` and both `correct_threshold`s; review `experiment.forge` and job-shop's `cpsat_time_limit_s`.
2. Export `ANTHROPIC_API_KEY`; consider raising `runtime.max_usd`.
3. Freeze each env, verify, and commit `prereg/`.
4. Run `run_forge`, then `run_test`, per env.
5. Run `analysis.build`, then commit the results and deploy.
