# Cross-case checks (Person 5)

Checks report problems to the group. They never block a run and never edit another person's
files (plan section 6.6). Scripts are in `scripts/checks/`.

## Leak tests: Overcooked and job-shop (Nov 30, 2026)

Run from a clean export of `origin/main` @ `6b00aa1` (`git archive` + fresh `uv sync`), not
from an owner's working tree. macOS, sandbox backend `sandbox-exec`, so no test was skipped.

| Env | Test | Result |
|-----|------|--------|
| overcooked | `test_test_instances_hide_seeds` | pass |
| overcooked | `test_api_module_has_no_heavy_imports` | pass |
| overcooked | `test_dev_and_eval_seeds_differ_but_both_score` | pass |
| jobshop | `test_test_instances_hide_seeds_and_use_test_regime` | pass |
| jobshop | `test_task_spec_does_not_reveal_regime_parameters` | pass |
| jobshop | `test_policy_never_sees_the_future` | pass |
| jobshop | `test_rules_and_reference_policy_use_only_the_public_api` | pass |
| jobshop | `test_api_module_has_no_heavy_imports` | pass |
| shared | `test_prereg.py::test_test_seeds_disjoint_from_practice` | pass |
| shared | `test_prereg.py::test_test_seeds_only_loadable_from_run_test` | pass |
| shared | `test_prereg.py::test_only_run_test_references_test_seeds` | pass |

11 of 11 pass. The full `tests/test_overcooked.py` and `tests/test_jobshop.py` suites also pass
on the same checkout: 54 passed in 2 min 20 s.

### Gaps for the owners

These are not failures, only missing checks.

1. **Overcooked (Person 1):** no test asserts that `task_spec` and `api_docs` do not contain the
   reference policy or its score, which plan section 5 asks of every env.
   `test_test_instances_hide_seeds` checks only `params["features"]` and `instance_id`. It does
   not check the whole `params`.
2. **Job-shop (Person 2):** the seed check covers the whole `params`, and the spec check covers
   the regime parameters. Nothing asserts that the hindsight reference (`wt_ref`, CP-SAT
   schedule) stays out of `task_spec`. The risk is low today, because the reference is computed
   outside `params`.

Forecasting and invoices: still waiting for those envs to be built.

## Dedupe (own env)

`uv run pytest tests/test_dedupe.py`: 21 passed, including
`test_no_leak_task_spec_api_docs_and_solver_input`. That test captures exactly what the sandbox
receives and checks that it holds only the 9 public record fields. It also checks that no
truth, ambiguous-pair or household label and no seed appears in `task_spec`, `api_docs` or the
solver input.

## Config identity

**Teacher model: the team chose `claude-fable-5-2`** as teacher, mentor and arm D for all cases.

`scripts/checks/config_identity.py`, run on `origin/main` @ `adc5978` (Nov 30, 2026) on all four
config files, with `config.pilot.yaml` as the reference:

| File | `teacher_model` | Shared `experiment` section vs `config.pilot.yaml` |
|------|-----------------|-----------------------------------------------------|
| `config.pilot.yaml` | `claude-opus-5-5` | reference |
| `config.yaml` | `claude-fable-5-2` | differs in 11 fields |
| `config.dedupe.yaml` | `claude-fable-5-2` | differs in 1 field: `teacher_model` |
| `config.overcooked.yaml` | `claude-fable-5-2` | differs in 13 fields |

1. **`config.pilot.yaml` still has `claude-opus-5-5` (Person 2).** It is the only file not on the
   team's choice, and it is the reference for the per-env configs. Once it is changed,
   `config.dedupe.yaml` is identical to it in the shared section.
2. **`config.overcooked.yaml` (Person 1)** differs on purpose, as its header says: `arms` (adds U),
   `max_tool_calls` 4, `mentor_rounds` 4, `repeats` 3, `skill_snapshots` [1, 3, 5]. Not on
   purpose: it has no `forge.teacher_instances` (5 entries missing) and the old
   `allowed_imports` list without `re`, `json`, `decimal`, `datetime`, `statistics`,
   `unicodedata`, `difflib`. It also does not load (see Findings below).
3. **`config.yaml`** is the full design, not the pilot: `arms` (adds B_docs), `max_tool_calls` 4,
   `mentor_rounds` 4, `repeats` 3, `skill_snapshots` [1, 3, 5], and no `forge.teacher_instances`.
4. `config.jobshop.yaml`, `config.forecast.yaml` and `config.invoices.yaml` do not exist on main yet.

Re-run before `analysis/build.py`, after the pilot config and the missing per-env configs land.

## Budget watch

`scripts/checks/budget.py`: no real spend yet. Re-run during each forge with every person's
ledger, for example `budget.py overcooked=<path>/calls.jsonl:100 jobshop=<path>/calls.jsonl:100` (cap: 100 USD per person).

## Course review

`scripts/checks/course_lint.py`: no forged courses under `contexts/` yet. Run it as each forge
finishes, then read every package by hand.

## Findings: Overcooked freeze vs core PR timing (Nov 30, 2026)

Checked on `env/dedupe` after merging `origin/main` @ `fad6d8d`. This branch does not change any
of the files named below, so the results are the same as on main. Nothing in `prereg/` was changed.

The Overcooked prereg was frozen at 20:04 (`28e61c2`). The core PR (#6) was merged into main at
20:19, 15 minutes later, and changed shared, hashed files.

1. **The Overcooked freeze no longer verifies (Person 1, Person 2).**
   `uv run python prereg/freeze.py --env overcooked --verify` exits 1 and reports 13 items
   "changed after freezing": `config.yaml#experiment`, `skillforge/analysis/build.py`,
   `skillforge/config.py`, `skillforge/envs/__init__.py`, `skillforge/forge/author.py`,
   `skillforge/forge/run_forge.py`, `skillforge/forge/teacher.py`,
   `skillforge/harness/build_b_docs.py`, `skillforge/harness/run_practice.py`,
   `skillforge/harness/run_test.py`, `skillforge/harness/solve.py`, `skillforge/prereg.py`,
   `skillforge/sandbox/runner.py`.
2. **One test fails on main (Person 1 or Person 2).**
   `tests/test_analysis.py::test_analyze_env_end_to_end` asserts `r["prereg"] == {"frozen": False}`
   and reads the real `prereg/overcooked/`, which is now frozen. Full suite: 256 passed, 1 failed.
3. **`config.overcooked.yaml` does not load on main (Person 1).** `EnvsConfig` now requires
   `forecast`, `invoices` and `dedupe`, and the file has none of them (3 validation errors). The
   same verify command with `SKILLFORGE_CONFIG=config.overcooked.yaml` stops there.

The group has to decide whether Overcooked is re-frozen on current main or run from the commit it
was frozen on. Any Overcooked test run done after the core PR should say which.

## Dedupe forge (stopped) (Nov 30, 2026)

The real dedupe forge (`config.dedupe.yaml`, teacher `claude-fable-5-2`, run `20261130T201541Z-98a7dd`)
was stopped before it finished. The real test was not run. The prereg (`prereg/dedupe/`) is frozen
and still verifies.

**Completed:**
- Teacher solves: all 4 practice instances (12 Fable calls).
- Skill v1: written and valid on the first attempt (`contexts/dedupe/C0/v1` and `C1/v1`,
  committed as written by the forge; C0/v1 is a fixed copy of C1/v1).
- Round 1 practice: all 8 Haiku results (C1@v1 and C0@v1 on 4 instances).

**Not done:** skill v2 and v3 (no mentor rewrite finished), `forge.json`, the test run.

**How it stopped:** Person 5 stopped the process by hand at about 21:46 (20:46 UTC) to save API
spend. The last call in `runs/calls.jsonl` is at 21:41 (20:41 UTC). It was stopped while Fable
was writing v2, shortly after the website rebuild. The rebuild did not cause it. The call that
was in flight is not in the ledger and may still have been billed (up to about 1.30 USD).

**Spend:** 13.87 USD over 43 calls: 12.78 teacher solves, 0.91 skill v1, 0.18 Haiku practice.

**Practice scores against the frozen `correct_threshold` of 0.3:**

| Who | Scores on the 4 practice instances | At or above 0.3 |
|-----|------------------------------------|-----------------|
| Fable (teacher, no skill) | 0.21 to 0.43 | 1 of 4 |
| Haiku + skill v1 (C1@v1 and C0@v1) | 0.00 to 0.19 | 0 of 8 |

For comparison, the hand-written reference policy scores 0.50 to 0.63 on practice.

**Findings:**
1. **5 of 13 Fable calls hit the 32,000-token `max_tokens` cap** and returned no usable answer.
   That is about 6.40 USD of the 13.87 USD. The cap is in the shared `experiment` section, so
   other cases with Fable as teacher or arm D may see the same waste.
2. **The threshold of 0.3 may be too high for this env.** It was set from the hand-written
   reference policy, and the models score well below that policy. With these scores the test
   would likely show few correct results and no break-even.
3. **`run_forge` cannot resume.** It always starts with the teacher solves and refuses to start
   while `contexts/<env>/C0` or `C1` exists. Continuing from v1 needs a separate driver script
   (a deviation from the preregistered procedure), or a full restart that pays for the teacher
   stage again (about 14 USD).
