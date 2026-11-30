# Job-shop: correct_threshold = 0.5

The score is in [0, 1]: 0 is EDD and 1 is the hindsight reference (the better of CP-SAT with
hindsight and the best dispatching rule). A result counts as correct at **0.5**, meaning it closes
at least half of the gap between EDD and the hindsight reference.

## Method

Each classic rule is scored through the real pipeline: sandbox, replay and the CP-SAT reference at
the frozen `cpsat_time_limit_s` of 60. Each evaluation covers 3 scenarios. Two sets of instances:

- **Practice:** the 10 practice instances, on their public practice evaluation seeds. The mentor
  rounds' regression gate uses these.
- **Test-regime stand-ins:** 10 instances from the test-regime generator on public seeds
  7000000–7000009. These are not the hidden test seeds, which `freeze` draws at random.

Reproduce with `uv run python reports/jobshop-calibration.py <repo> <out.json>`. The raw scores
are in `jobshop-calibration.json`.

## Results

| Rule | Practice: median | Practice: ≥ 0.5 | Stand-ins: median | Stand-ins: ≥ 0.5 |
|---|---|---|---|---|
| EDD | 0.00 | 0 / 10 | 0.00 | 0 / 10 |
| SPT | 0.00 | 1 / 10 | 0.10 | 2 / 10 |
| WSPT | 0.17 | 1 / 10 | 0.44 | 4 / 10 |
| ATCS (the env's reference policy) | 0.47 | 5 / 10 | 0.49 | 5 / 10 |

ATCS on the stand-ins: 0.19, 0.26, 0.37, 0.42, 0.46, 0.52, 0.61, 0.81, 0.86, 0.88.

## Why 0.5

- EDD, the zero point, never clears it, so doing nothing smart never counts as correct.
- ATCS is a textbook rule of about 20 lines. It clears the threshold on half of both sets, the
  same "competent play" bar as Overcooked's 3.5, where the reference policy cleared 6 of 10. That
  leaves room above a textbook answer for a course to make a difference.
- Simpler rules (SPT, WSPT) clear it only sometimes, so the threshold separates good dispatching
  from average dispatching.

**Caveat:** at 1 repeat, the regression gate in the mentor rounds is noisy near the threshold.
ATCS scores 0.40 and 0.54 on two of the six round instances (practice 00 and 01).
