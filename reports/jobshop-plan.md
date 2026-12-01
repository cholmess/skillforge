# Job-shop plan (Person 2)

> **Status: stopped, no test results. See `reports/jobshop.md`.** This is the plan as it stood
> before the forge. Three corrections:
> - The config was identical in its shared section to a *proposed* pilot (`core/followup`) that was
>   never merged. It is not identical to `config.pilot.yaml` on `main`.
> - The cost table rests on assumed token sizes in `docs/pilot-report.md`, not on measured costs.
>   The 3 finished Fable teacher solves averaged 1.50 USD.
> - Whether 15 results per arm would give conclusive intervals was not tested; the bootstrap
>   resamples the 5 instances.

What job-shop was set up to run and why each setting was chosen.

## Settings and why

`config.jobshop.yaml` is the proposed pilot (Overcooked's settings) with only these changes:

| Setting | Value | Why |
|---|---|---|
| `envs.jobshop.n_test` | 5 | 5 hidden instances × 3 repeats = 15 results per arm. Arm D (Fable, cold) costs about $2 per instance and repeat, so `n_test` 10 would cost about $90 and leave no room for UpSkill inside 100 USD. |
| `envs.jobshop.correct_threshold` | 0.5 | Closes at least half the EDD-to-hindsight gap. EDD never clears it. ATCS, a textbook rule, clears it on half the instances. Details in `reports/jobshop-calibration.md`. |
| `forge.teacher_instances.jobshop` | `[0..5]` (unchanged from the pilot) | The teacher learns on the same 6 practice instances the mentor rounds use. It includes the validation instances `[0, 1, 2]`, as required. |
| `runtime.max_usd` | 80 | 100 USD per person, minus about $20 for UpSkill. Arm U's skill is built outside the harness, so its spend is billed to the same credits but not counted in `runs/calls.jsonl`. |

`n_practice` (10) and `cpsat_time_limit_s` (60) keep their defaults. Calibration used the same
60 s limit, so the reference values it measured are the ones the run will use.

## Expected cost

| Item | Central | Range |
|---|---|---|
| Fable teacher solves (6) | ~$13 | $6–21 |
| Fable arm D solves (5 × 3 = 15) | ~$32 | $16–52 |
| Fable package writes (v1 + 4 mentor rounds) | ~$8 | $5–15 |
| Haiku solves | ~$4 | $3–6 |
| **Harness total** | **~$57** | **$30–94** |
| UpSkill (arm U), outside the ledger | not measured yet | target ≤ $20 |

**Stop rule:** if the forge alone passes $35, stop before the test run and decide with the group.
That's the central forge estimate plus a margin, and leaves the test run within the cap.

## Order of work

1. Core PR (#6) merged. (The shared-design follow-up was never merged.)
2. `uv run pytest tests/test_jobshop.py` green, plus the full dry run (done on the core branch).
3. Arm U: `uv run python scripts/upskill_kit.py make --env jobshop`, build the skill with UpSkill
   on practice instances only, then `audit` and `import`. This must happen **before** freezing.
4. `prereg/freeze.py --env jobshop`, then commit `prereg/jobshop/`.
5. Forge (real spend), check the ledger and read the course by hand.
6. Test run: arms A, C0, C1, U and D on the 5 hidden instances.
7. `reports/jobshop.md`: results table, one mentor-corrected Haiku mistake, what failed.
