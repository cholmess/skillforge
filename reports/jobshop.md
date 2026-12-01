# Job-shop (Person 2): stopped before the test

**There are no job-shop test results.** The forge was stopped by hand during the teacher stage, to
save API credits. No course was written, no mentor round ran and no arm (A, C0, C1, U, D) was
tested. Nothing here says whether the hypothesis holds for job-shop. The success criterion is
**not evaluated**, which is different from "not met".

| Step | Status |
|---|---|
| Threshold calibration (`reports/jobshop-calibration.md`) | done |
| Arm U skill (`contexts/jobshop/U/`) | done, 0.70 USD, from one practice room |
| Preregistration (`prereg/jobshop/`) | frozen before the forge |
| Teacher practice solves | 3 of 6 finished |
| Skill v1, mentor rounds, `forge.json` | not done |
| Test run | not done |

## What the teacher did (run `20261130T202339Z-fc3008`)

`claude-fable-5-2` without a course, on **practice** instances. These are not test scores and not
arm D. Three were cut off when the process was stopped and have no score; they are not zeros.

| Practice instance | Teacher score | ATCS rule (calibration) | Calls | Cost |
|---|---|---|---|---|
| js-practice-00 | 0.779 | 0.402 | 5 | $1.77 |
| js-practice-03 | 0.961 | 0.899 | 5 | $1.39 |
| js-practice-04 | 0.990 | 0.205 | 5 | $1.33 |
| js-practice-01 | unfinished | 0.537 | 3 | $0.18 |
| js-practice-02 | unfinished | 0.192 | 3 | $0.16 |
| js-practice-05 | unfinished | 0.312 | 3 | $1.08 |

All three finished solves are above the frozen threshold of 0.5. Three practice instances, one
repeat each: descriptive only. They may also be the easier half, since they finished first.

## Spend

- Ledger: **5.92 USD** over 24 calls, all teacher.
- Calls in flight at the stop are not in the ledger and may still have been billed: at most 3,
  up to about 4 USD in total.
- UpSkill (arm U): 0.70 USD, computed from its transcripts; not in the ledger.

## Limits to declare

- **The design differs from forecast and dedupe.** The frozen job-shop config follows Overcooked
  (Fable, `max_tool_calls` 4, `repeats` 3, arm U, 4 mentor rounds). `config.pilot.yaml` on `main`
  has Opus, 3, 1, no U and 2 rounds. A later run would be comparable with Overcooked's settings only.
- **Arm U** comes from one room (js-practice-00), which the first Haiku session had already passed
  (0.67). Its skill contains a complete policy tuned on that room's dev seeds, and states that
  `SimState` gives no job progress, although the API exposes `st.jobs[j].next_op`. Imported
  verbatim and never tested.
- The import tool counted 2 lines shared with the reference policy; they are boilerplate (API
  import, class line or `__init__` signature).
- The forge cannot resume. Finishing means paying for all 6 teacher solves again.

## Files

`results/jobshop/partial/` holds the ledger, the config and the teacher's practice results and
transcripts. There is deliberately no `bundle.json` and no `test/` folder, so
`scripts/aggregate.py` reports job-shop as not delivered and the site skips it.
