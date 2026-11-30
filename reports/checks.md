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

`scripts/checks/config_identity.py`: `config.dedupe.yaml` is IDENTICAL to `config.pilot.yaml` in
the shared `experiment` section. The other `config.<env>.yaml` files do not exist on this branch
yet. Re-run on Sun 29 before `analysis/build.py`.

`config.dedupe.yaml` now differs from `config.pilot.yaml` in one field only, on purpose: `experiment.teacher_model` is `claude-fable-5-2`, not `claude-opus-5-5` (Nov 30, 2026).

## Budget watch

`scripts/checks/budget.py`: no real spend yet. Re-run during each forge with every person's
ledger, for example `budget.py overcooked=<path>/calls.jsonl:100 jobshop=<path>/calls.jsonl:100` (cap: 100 USD per person).

## Course review

`scripts/checks/course_lint.py`: no forged courses under `contexts/` yet. Run it as each forge
finishes, then read every package by hand.
