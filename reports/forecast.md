# Case 3: demand forecasting with censored sales

**Status (30 Nov 2026): environment built, validated and frozen; the experiment was not run.**
The only paid forge was stopped at 4.81 USD of a 5 USD cap before it produced a course. There is
no result for the hypothesis in this case. Branch: `env/forecast`.

## What was built

`skillforge/envs/forecast/`, following the same contract as job-shop. The policy is
`Policy(problem).forecast()`: it receives 40 products x 5 stores x 730 days as numpy arrays and
returns the expected demand for the next 28 days.

Score: `1 - (WAPE - WAPE_ref) / (WAPE_naive - WAPE_ref)`, clipped to [0, 1], averaged over 10
random futures. `WAPE_naive` is a seasonal-naive forecast (zero for a closed store). `WAPE_ref`
is the best of gradient boosting, a structural log-linear model and their average, all fitted
outside the sandbox with the hindsight stockout mask.

Planted difficulties:

| Trap | What it does |
|---|---|
| Censored sales | 35% of products (50% in the test regime) are chronically under-stocked, so sales understate demand |
| Leaking column | `restock_qty` is sized from realized demand in the history and is NaN in the future |
| Cold start | 15% of products launched in the last 30 days, with an introductory spike that decays |
| Post-promo dip | Demand falls for 5 days after a promotion |
| Seasonality and price | Strong yearly pattern; regular price changes in the history |
| Test-regime shift | Price increases on 40% of products, one store closes in the horizon, more stockouts |

Every evaluation also reports WAPE and bias per trap (often-out-of-stock products, new products,
promo days, days after a promo, price-increased products, closed-store days), so a mentor can see
which mistake a policy made.

## Calibration (no model involved)

Two hand-written policies, scored on 3 practice and 3 test-regime datasets:

| Policy | Practice | Test regime |
|---|---|---|
| Simple heuristic: recent level, weekday profile, promo lift (the dry-run policy) | 0.17, 0.37, 0.42 | 0.50, 0.57, 0.38 |
| Careful numpy-only policy: uncensors with the delivery ledger, models each trap | 0.94, 1.00, 1.00 | 0.95, 0.95, 0.97 |

- Reference WAPE is about 0.40-0.43 and naive WAPE about 0.61-0.70. Most of the reference's error is
  the noise in daily demand, so the usable range is narrow in WAPE terms.
- Stockout days: 16-18% in practice, 21-25% in the test regime.
- On a test-regime dataset the simple heuristic is biased -41% on often-out-of-stock products,
  +12% on days after a promo and +10% on price-increased products.
- `correct_threshold` is 0.65, between the two policies.
- The careful policy was a one-off check and is not in the repository.

## Checks that passed

- `tests/test_forecast.py`: 18 tests pass in WSL (Ubuntu 22.04, bubblewrap sandbox), including the
  test that `task_spec` and `api_docs` do not expose the ground truth or the reference.
- `run_forge --dry-run` and `run_test --dry-run` complete with the mock model; all arms valid.
- In the sandbox the policy takes under 1 s and about 60 MB (limits: 60 s, 1024 MB).
- `prereg/forecast` is frozen and verifies against the current config and code.

## What failed: the forge

| | |
|---|---|
| Teacher model | `claude-opus-5-5`, effort high (the pilot config's teacher; `config.yaml` names `claude-fable-5-2`) |
| Phase reached | Teacher solving practice datasets. No course, no mentor round, no test run |
| Calls | 16, on all 10 practice datasets |
| Output tokens | 222,247 in total; one call hit the 32,000-token limit and was cut off |
| Spend | 4.81 USD of the 5 USD cap |

Cause: the forge ran with the uncut pilot settings (10 practice datasets, 4 dev runs per solve,
high effort). The plan's cost reductions belong to the core PR, which had not landed. At about
0.50 USD per practice dataset the teacher phase alone needed the whole cap. The plan's 70% rule was
passed before the run was stopped; nothing was reported to the group at that point.

## What changed afterwards

The design was trimmed and re-frozen (no test run had happened): 3 practice datasets, 5 test
datasets, 2 dev runs per solve, 1 mentor round (snapshots v1 and v2), teacher and mentor effort
medium, 2 authoring attempts, 3 calls in flight. Estimated cost of forge plus test with this design:
4.50-5.70 USD, of which about 3 USD is arm D. Paid runs were then paused; the trimmed design has not
been run.

## Caveats for whoever picks this up

- **Shared files.** The branch registers `forecast` in `ENV_NAMES`, the `--env` choices,
  `config.py`, `config.yaml`, `config.pilot.yaml`, `pyproject.toml` and `uv.lock`. This overlaps
  the core PR and changes the shared hashes: after the core PR lands, the forecast prereg must be
  re-frozen.
- **Line endings.** The prereg hashes raw bytes and was frozen with LF. A Windows checkout with
  CRLF conversion fails verification (`git config core.autocrlf false`, then re-checkout).
- **Sandbox and uv.** Recent uv links the venv's Python through a version-alias directory that the
  sandbox does not mount, and every sandboxed run fails. Workaround used here: point
  `<venv>/bin/python` at the real install path and run with `uv run --no-sync`.
- **The reference is not a strict ceiling.** The careful policy beat it by 0.006 WAPE on one
  practice dataset (clipped to 1.0).
- **The leak trap is weak.** `restock_qty` is NaN in the future, so using it cannot hurt a forecast
  directly; it only inflates a policy's own validation, and the declared-error metric that would
  show this is optional.
- **Slice names are visible to every arm** through the dev feedback, which hints at the traps.
- **No instance gate.** Unlike job-shop, datasets with a narrow naive-to-reference gap are not
  rejected.
- **Small test set.** With 5 test datasets the confidence intervals will be wide.
