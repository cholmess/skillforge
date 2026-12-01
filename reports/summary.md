# SkillForge: summary of the four cases

Generated 2026-11-30T20:31:14.611153+00:00 by `scripts/aggregate.py build`.

**Success criterion:** C1 (Haiku with course and mentor, last snapshot) reaches 90% or more of D's quality (expensive model, no course) at 30% or less of D's cost per correct result.

## Final table

| Case | C1 quality, % of D (95% CI) | C1 cost per correct, % of D | Time per solve, C1 vs D | Break-even | Criterion |
|---|---|---|---|---|---|
| overcooked | 92% (n/a, 1 test instance) | 0% ($0.0095 vs $2.47) | 63 s vs 7.0 min | 18 correct results | met |
| jobshop | not delivered | | | | |
| forecast | not delivered | | | | |
| invoices | not delivered | | | | |

Criterion met in 1 of 1 analyzed case(s): overcooked.

- Quality is the mean test score of C1 divided by D's, paired by test instance; the CI is a paired bootstrap over test instances.
- Cost per correct result is an arm's total solve cost divided by its results at or above the case's `correct_threshold`.
- Time is model time per solve (sum of API latency over the solve's calls), without sandbox evaluation.
- The criterion is judged on point estimates. A difference between arms is only called higher or lower when its 95% CI excludes zero (see each case below).

## Comparability

Fewer than two configs were available, so the shared experiment sections were not compared.

## overcooked

- Models: teacher, mentor and D `claude-fable-5-2`; student `claude-haiku-5-5`.
- Test run `20261130T202124Z-5157ad`: 1 test instance(s) x 3 repeat(s); `correct_threshold` 3.5.
- Preregistration: frozen 2026-11-30 at commit `550271a0c4`, experiment hash `ccb8f1b8b01e`; verifies now.

| Arm | Model | Mean score (95% CI) | Scores, each instance x repeat | Valid | Correct | Cost per task | Cost per correct |
|---|---|---|---|---|---|---|---|
| A | claude-haiku-5-5 | 2.11 (n/a) | 0, 0, 6.33333 | 100% | 1 of 3 | $0.0142 | $0.0426 |
| C0@v1 | claude-haiku-5-5 | 6.33 (n/a) | 6.33333, 6.33333, 6.33333 | 100% | 3 of 3 | $0.0164 | $0.0164 |
| C1@v1 | claude-haiku-5-5 | 4.22 (n/a) | 0, 6.33333, 6.33333 | 100% | 2 of 3 | $0.0127 | $0.0191 |
| C1@v3 | claude-haiku-5-5 | 6.22 (n/a) | 6, 6.33333, 6.33333 | 100% | 3 of 3 | $0.0114 | $0.0114 |
| C1@v5 | claude-haiku-5-5 | 6.22 (n/a) | 6, 6.66667, 6 | 100% | 3 of 3 | $0.0095 | $0.0095 |
| U | claude-haiku-5-5 | 5.56 (n/a) | 6, 6, 4.66667 | 100% | 3 of 3 | $0.0111 | $0.0111 |
| D | claude-fable-5-2 | 6.78 (n/a) | 6.33333, 7, 7 | 100% | 3 of 3 | $2.47 | $2.47 |

- uplift: difference 4.11 (one test instance: no CI, no verdict).
- mentor_value: difference -0.11 (one test instance: no CI, no verdict).
- vs_upskill: difference 0.67 (one test instance: no CI, no verdict).
- gap_to_frontier: difference -0.56 (one test instance: no CI, no verdict).
- noise_check_C1v1_vs_C0: difference -2.11 (one test instance: no CI, no verdict).
- One-time cost (forge): $43.31. Break-even: 18 correct results.
- Arm U is Haiku + the skill built by HKUDS UpSkill (imported verbatim, 11103 chars). Its one-time cost, $0.7901, was computed from the Claude Code transcripts at config prices and is not in the ledger.
- Criterion: met.
- Warning: only one test instance: no confidence intervals (a bootstrap over test instances needs several), so differences between arms are descriptive only.

## Not delivered

jobshop, forecast, invoices.
