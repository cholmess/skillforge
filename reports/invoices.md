# Case 4: Invoices (DRAFT)

> Status: env built and tested; core PR pending; not frozen; no API runs yet.
> Sections marked **TBD** are filled in after the test run.

## Result in one line

**TBD**: C1 reaches __% of D's quality at __% of D's cost per correct result → criterion **met / not met**.

## Task

The policy is Python code: `Policy(batch).extract(text) -> dict`. It runs once per batch of
25 invoices and receives only the OCR text of each invoice. It must return vendor, number,
ISO date, currency, line items (description, quantity, unit price, tax rate, line total),
subtotal, taxes, total, and `flags` for documents with errors (`total_mismatch`,
`duplicate_number`). Haiku writes the extractor; it does not read each invoice itself.

## Regimes

| | Practice (teacher sees) | Test (hidden seeds) |
|---|---|---|
| Vendor templates | 0-19 | 20-29 only, never seen in practice |
| Locales | US, UK, DE, NL, ES, FR | the same plus CH, IT, PT, SE |
| Layouts | table with pipes, aligned columns | the same plus a stacked item layout |
| Labels | 2 wordings per field | a third wording, preferred in the test |
| OCR noise | 1% of digits, 10% of lines misaligned | 3% of digits, 30% of lines misaligned |
| Planted errors | ~10% of invoices | ~18% of invoices |

## Planted traps

- Number formats 1,234.56 / 1.234,56 / 1 234,56 / 1'234.56; rates such as 5,5%.
- Dates whose day/month order depends on the vendor's country (US = month first), month
  names in eight languages, and a due date next to the issue date.
- Customer block ("Bill to") that can be mistaken for the vendor, sometimes in another country.
- Several tax rates, line discounts in a column that can be mistaken for the tax rate, global
  discounts, reverse charge (0% with a legal note).
- Credit notes with negative amounts written as -x, (x) or x- (the last one is test-only).
- Descriptions wrapped over two rows; a converted total in another currency in the footer;
  IBANs full of digits.
- OCR: O/0, l/1, I/1, S/5 inside numbers; misaligned columns.
- Totals that do not add up and repeated invoice numbers, which must be flagged, not fixed.

## Scoring

- Field F1 over every field of every invoice (text ignoring case and spacing, amounts exact to
  the cent, line items matched one to one) and flag F1 over the batch.
- Quality = 0.8 x field F1 + 0.2 x flag F1.
- Score = (quality - regex baseline quality) / (1 - baseline quality), clipped to [0, 1]. The
  baseline (score 0) is a simple regex extractor run on the same texts; score 1 is perfect
  extraction (the ground truth, known by construction).
- The ground truth never leaves the parent process: the model sees only `task_spec` (one sample
  text per vendor) and `api_docs`; the sandbox receives only the texts. Tests enforce both.

## Calibration and `correct_threshold`

Policies of increasing skill, scored with the env's own scoring (no API calls). Practice =
the 10 real practice batches; test = 20 test-regime batches on throwaway seeds. Reproduce with
`uv run python reports/invoices_calibration.py`.

| policy | regime | mean | min | >= 0.7 | >= 0.75 | >= 0.8 | >= 0.85 | >= 0.9 |
|---|---|---|---|---|---|---|---|---|
| baseline (regex) | practice / test | 0.000 / 0.000 | 0.000 / 0.000 | 0% / 0% | 0% / 0% | 0% / 0% | 0% / 0% | 0% / 0% |
| header only (no lines, no flags) | practice / test | 0.183 / 0.199 | 0.140 / 0.136 | 0% / 0% | 0% / 0% | 0% / 0% | 0% / 0% | 0% / 0% |
| first attempt (no OCR fix, D/M dates, no flags) | practice / test | 0.720 / 0.712 | 0.693 / 0.670 | 80% / 65% | 0% / 0% | 0% / 0% | 0% / 0% | 0% / 0% |
| no flags | practice / test | 0.744 / 0.751 | 0.719 / 0.737 | 100% / 100% | 50% / 50% | 0% / 0% | 0% / 0% | 0% / 0% |
| no OCR fix | practice / test | 0.917 / 0.891 | 0.807 / 0.837 | 100% / 100% | 100% / 100% | 100% / 100% | 90% / 85% | 60% / 30% |
| no duplicate check | practice / test | 0.943 / 0.939 | 0.719 / 0.880 | 100% / 100% | 90% / 100% | 90% / 100% | 90% / 100% | 80% / 90% |
| D/M dates only | practice / test | 0.982 / 0.982 | 0.900 / 0.945 | 100% / 100% | 100% / 100% | 100% / 100% | 100% / 100% | 90% / 100% |
| full reference | practice / test | 0.985 / 0.982 | 0.908 / 0.945 | 100% / 100% | 100% / 100% | 100% / 100% | 100% / 100% | 100% / 100% |

**Proposed `correct_threshold: 0.8`.** A result counts as correct when the extractor reads
the fields reliably on unseen vendors and catches the planted errors:
- every policy that never flags stays below it (flags are 20% of quality, so they cap at ~0.75);
- a plausible first attempt (~0.71) does not count as correct;
- the full reference clears it on every batch, and a policy missing only one skill (OCR
  repair or the duplicate check) still mostly clears it.

0.85 would also separate "no OCR fix" more often; 0.9 is too close to the reference's own
minimum (0.908 on practice) to be fair.

## Results (TBD)

| arm | n | mean score [95% CI] | valid | cost (USD) | cost per correct | time |
|---|---|---|---|---|---|---|
| A (Haiku, no course) | | | | | | |
| C0 (Haiku + course v1, no mentor) | | | | | | |
| C1 (Haiku + course + mentor) | | | | | | |
| D (expensive model, no course) | | | | | | |

Preregistered contrasts (a difference is called higher or lower only if its CI excludes zero):

| contrast | difference [95% CI] | reading |
|---|---|---|
| C1 - A | | |
| C1 - C0 | | |
| C1 - D | | |

- C1 quality as % of D: **TBD** (criterion: >= 90%)
- C1 cost per correct result as % of D: **TBD** (criterion: <= 30%)
- Break-even: **TBD**
- Forge cost: **TBD** (cap 5 USD)

## Replay: a Haiku mistake corrected by the mentor (TBD)

Take it from `runs/.../replays/<label>/<instance>_r<k>.json` (`mistakes`: invoice text,
prediction, truth, per-field result) and the mentor's tip in the course version that fixed it.

- The mistake: **TBD**
- The mentor's tip: **TBD**
- After: **TBD**

## What failed / limitations

- **The date-order trap is weak in the test.** Only one of the ten test vendors is in the US,
  so ignoring month-first dates costs almost nothing (0.982 vs 0.982). The other traps carry
  the weight.
- **Flags weigh a lot.** A policy that never flags caps at ~0.75, below the threshold. This is
  intended (the plan asks to flag, not fix), but it means "correct" depends heavily on two
  small checks.
- **run_dev feedback is the score only**, as in the other envs; the per-field breakdown is
  stored in the metrics but not shown to the student.
- **Dev and eval read the same invoices with different OCR noise**, like job-shop scenarios on
  the same instance.
- The design tests "Haiku writes an extractor that is robust to new templates", not "Haiku
  extracts each invoice with the course in context" (see the plan, section 1).
- **TBD**: anything from the real runs.

## Reproduce

```bash
export SKILLFORGE_CONFIG=config.invoices.yaml
uv run pytest tests/test_invoices.py
uv run python -m skillforge.harness.run_test --env invoices --dry-run
uv run python prereg/freeze.py --env invoices
uv run python -m skillforge.forge.run_forge --env invoices
uv run python -m skillforge.harness.run_test --env invoices
```
