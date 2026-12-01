# Case 3: demand forecasting with censored sales

**Status (1 Dec 2026): forge and test run done. Arm D is incomplete (8 of 10 datasets).**
On the 8 hidden test datasets where every arm has a result, Haiku with the mentored course scores
higher than Haiku alone, and is not distinguishable from Fable alone, at about 1.5% of Fable's
cost per correct result. Branch: `env/forecast`. Test run: `20261201T000616Z-f26a86`.

## Result

Design: teacher, mentor and arm D are `claude-fable-5-2` at medium effort; the student is
`claude-haiku-5-5`. 4 practice datasets for the teacher, 2 mentor rounds (course v1 -> v3),
10 hidden test datasets from the shifted regime, 1 repeat, `correct_threshold` 0.65.

| Arm | What it is | Mean score | 95% CI | Correct (>= 0.65) | Cost per correct (USD) |
|---|---|---|---|---|---|
| A | Haiku alone | 0.583 | [0.388, 0.748] | 3 of 10 | 0.021 |
| C0@v1 | Haiku + fixed course v1 | 0.741 | [0.595, 0.878] | 7 of 10 | 0.034 |
| C1@v1 | Haiku + course v1 | 0.793 | [0.653, 0.911] | 7 of 10 | 0.033 |
| C1@v3 | Haiku + course after 2 mentor rounds | 0.947 | [0.857, 0.999] | 9 of 10 | 0.023 |
| D | Fable alone | 0.868 | [0.753, 0.948] | 7 of 8 | 1.50 |

Means and intervals are over the 8 datasets with a result in every arm (`fc-test-05` and
`fc-test-08` are dropped from the paired statistics because arm D failed there). The "correct"
counts are over each arm's own valid results.

Preregistered contrasts (paired bootstrap, 8 datasets):

| Contrast | Difference | 95% CI | Excludes zero |
|---|---|---|---|
| Uplift: C1@v3 - A | +0.364 | [0.195, 0.572] | yes |
| Mentor value: C1@v3 - C0@v1 | +0.206 | [0.003, 0.384] | yes, barely |
| Gap to frontier: C1@v3 - D | +0.079 | [-0.033, 0.218] | no |
| Noise check: C1@v1 - C0@v1 (same course) | +0.051 | [-0.095, 0.191] | no, as expected |

- **Teaching helped.** The course lifts Haiku by 0.36; the interval excludes zero.
- **The mentor rounds added to it**, but the interval's lower end is at 0.003, so this is weak evidence.
- **Haiku with the course is not shown to be better than Fable.** The difference is +0.08 with an
  interval that includes zero. The honest wording is "comparable".
- **Success criterion** (C1 at >= 90% of D's quality and <= 30% of its cost per correct result):
  met on these numbers. C1@v3 is at 109% of D's mean score and 1.5% of its cost per correct result.
- **Break-even:** the forge cost 9.18 USD once; the course pays for itself after 7 correct results.

### What limits this result

- **Arm D is incomplete.** Two D solves (`fc-test-05`, `fc-test-08`) failed with an API error: the
  account reached its usage limit ("You will regain access on 2027-01-01"). The prereg says such
  results are excluded and rerun; they have not been rerun. The Haiku arms were complete.
- **Arm D ran at medium effort**, not high, to keep calls under the output limit and the cost down.
  A high-effort Fable might score higher, which would narrow or reverse the gap to C1.
- **Small sample:** 8 paired datasets, 1 repeat. Haiku's scores with the same course vary a lot
  between runs (in the forge, one practice dataset scored 0.16, 0.61 and 1.00 with course v1).
- **The course is very specific.** It has no complete policy and is inside the harness limits
  (105 code lines, about 8,000 tokens), but it includes a checklist of the model's components with
  a regularization strength for each. It is closer to a recipe than to general advice.
- **Different shared settings from the other cases:** Fable as teacher (the pilot config uses
  Opus), medium effort for teacher, mentor and D, and `max_tokens` 64000. Not directly comparable
  with cases run on the pilot config.
- **The cap was raised twice during the runs** (20 -> 30 -> 45 USD), by changing the value inside
  the running process. The cap is a runtime setting and is not part of the prereg.

### Per-dataset scores

| Arm | 00 | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 |
|---|---|---|---|---|---|---|---|---|---|---|
| A | 0.63 | 0.00 | 0.50 | 0.48 | 0.81 | 0.47 | 0.82 | 0.56 | 0.39 | 0.88 |
| C0@v1 | 0.86 | 0.64 | 1.00 | 0.70 | 0.54 | 0.91 | 0.38 | 0.83 | 0.82 | 1.00 |
| C1@v1 | 0.94 | 1.00 | 0.80 | 0.42 | 0.64 | 0.62 | 0.68 | 0.88 | 1.00 | 0.99 |
| C1@v3 | 1.00 | 1.00 | 0.64 | 1.00 | 0.95 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| D | 0.88 | 0.89 | 0.83 | 0.50 | 0.96 | failed | 1.00 | 0.93 | failed | 0.97 |

## Spend

| Step | USD | Outcome |
|---|---|---|
| Forge 1: Opus teacher, high effort, uncut pilot settings | 4.81 | stopped in the practice phase, no course |
| Forge 2: Fable teacher, high effort | 6.53 | stopped; 4 of 6 calls hit the 32,000-token limit |
| Forge 3: Fable, medium effort, 64,000 tokens | 0.19 | stopped by the owner after one call |
| Forge 4: same settings | 9.18 | completed: course v1, v2, v3 |
| Test run | 13.95 | Haiku arms complete; D 8 of 10 |
| **Ledger total** | **34.66** | |

In forge 4 the teacher's practice solves cost 6.14 USD, the mentor 2.40 USD and Haiku 0.64 USD.
In the test run arm D cost 13.21 USD and the four Haiku arms together 0.74 USD.

## What the forge showed (practice data)

Haiku's scores on the 4 practice datasets during the forge:

| Course | 00 | 01 | 02 | 03 |
|---|---|---|---|---|
| v1, round 1 | 0.16 | 0.63 | 0.88 | 0.67 |
| v2, round 2 | 1.00 | 0.98 | 1.00 | 0.94 |
| v3, acceptance check | 1.00 | 1.00 | 1.00 | 0.97 |

The mentor's first rewrite was rejected by the regression gate (Haiku fell to 0 on two datasets it
had solved with v1); the second attempt passed. The course teaches the planted difficulties:
sales are not demand, the delivery column is for detecting stockouts only, new products are pooled
with their category, the forecast must respond to announced prices, and validation is on the last
28 days.

## The environment

`skillforge/envs/forecast/`. The policy is `Policy(problem).forecast()`: it receives 40 products
x 5 stores x 730 days as numpy arrays and returns the expected demand for the next 28 days.

Score: `1 - (WAPE - WAPE_ref) / (WAPE_naive - WAPE_ref)`, clipped to [0, 1], averaged over 10
random futures. `WAPE_naive` is a seasonal-naive forecast (zero for a closed store). `WAPE_ref`
is the best of gradient boosting, a structural log-linear model and their average, all fitted
outside the sandbox with the hindsight stockout mask.

| Trap | What it does |
|---|---|
| Censored sales | 35% of products (50% in the test regime) are chronically under-stocked, so sales understate demand |
| Leaking column | `restock_qty` is sized from realized demand in the history and is NaN in the future |
| Cold start | 15% of products launched in the last 30 days, with an introductory spike that decays |
| Post-promo dip | Demand falls for 5 days after a promotion |
| Seasonality and price | Strong yearly pattern; regular price changes in the history |
| Test-regime shift | Price increases on 40% of products, one store closes in the horizon, more stockouts |

Calibration with hand-written policies (no model): a simple level/weekday/promo heuristic scores
0.17-0.57 and a careful numpy-only policy 0.94-1.0. Haiku alone (0.58) sits at the heuristic's
level; Haiku with course v3 (0.95) at the careful policy's.

Checks: `tests/test_forecast.py` passes (18 tests, WSL Ubuntu 22.04 with the bubblewrap sandbox);
`prereg/forecast` verifies against the config and code used for the runs.

## Caveats for whoever picks this up

- **Rerun the two failed D solves** once the API usage limit allows, then rebuild the analysis.
- **Line endings.** The prereg hashes raw bytes and was frozen with LF. A Windows checkout with
  CRLF conversion fails verification (`git config core.autocrlf false`, then re-checkout).
- **The reference is not a strict ceiling.** Scores are clipped at 1.0; a policy can beat the
  reference slightly.
- **The leak trap is weak.** `restock_qty` is NaN in the future, so using it cannot hurt a forecast
  directly, and the course teaches the legitimate use (stockout detection).
- **Slice names are visible to every arm** through the dev feedback, which hints at the traps.
- **No instance gate.** Datasets with a narrow naive-to-reference gap are not rejected.
- **One failing test on `main`:** `test_analyze_env_end_to_end` expects Overcooked not to be frozen.
