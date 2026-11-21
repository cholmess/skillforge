# Pilot: "course, not solutions" (Overcooked only)

Config: `config.pilot.yaml` (`SKILLFORGE_CONFIG=config.pilot.yaml`). Teacher, mentor and arm D:
`claude-opus-5-5`. Student: `claude-haiku-5-5`. Arms A, C0, C1 (v1 and v3), D. B_docs is not run.

## What changed

- A skill package is `SKILL.md` + optional `validators.py` + 0–6 `snippets/*.py` + `manifest.json`.
  The `examples/` directory, `MIN_EXAMPLES`/`MAX_EXAMPLES` and `example_min_score` are gone.
- `forge.skill.validate()` rejects any package that defines a policy anywhere: `class Policy`, a
  `def action` (the method the Overcooked driver calls) at any depth, or a binding of either name.
  Python files are checked with the AST. Fenced blocks in `SKILL.md` are parsed too, with a
  line-based fallback for blocks that don't parse.
- Size caps: at most 25 non-blank lines per snippet (`forge.snippet_max_lines`) and at most 120
  non-blank lines of code in the whole package (`forge.package_max_code_lines`). The 120 lines
  count snippets, `validators.py` and Python blocks in `SKILL.md`, because the student sees all three.
- `SKILL.md` must have the sections Mental model, Key concepts, Decision principles, Common
  mistakes and Self-check. From v2 on, it must also have Tips.
- `validators.py` runs on the teacher's own working practice policies, taken from its traces
  through the isolation guard. Those policies stay in memory: only their instance ids reach the
  manifest and `forge.json`, and a test checks this.
- The teacher and mentor prompts state the rules. The retry loop and the regression gate are unchanged.
- The forge skips B_docs when it isn't one of the arms. `run_test --dry-run --contexts-root`
  can test the contexts written by a dry-run forge.

## correct_threshold = 3.5

Scores are mean soups per 400-step episode on dev seeds. "Partner alone" is a policy that only
returns STAY.

| Layout | Reference policy | Partner alone |
|---|---|---|
| practice-00 corridor | 4.33 | 4.0 |
| practice-01 ring | 11.0 | 0 |
| practice-02 split | 6.0 | 0 |
| practice-03 corridor | 5.33 | 4.0 |
| cramped_room | 8.0 | 0 |
| asymmetric_advantages | 12.67 | 6.0 |
| coordination_ring | 11.0 | 0 |
| counter_circuit | 8.33 | 0 |
| forced_coordination | 8.0 | 0 |

I also scored 10 layouts from the test-family generators. These use public stand-in seeds, not
the hidden ones.
- **Reference policy:** 0.67, 2.33, 3.0, 3.33, 4.0, 4.0, 6.0, 6.0, 6.33, 6.67 (median 4.0)
- **Partner alone:** 0 on every layout except two `corridor_long` layouts, where it scores 2 and 3.

3.5 is just above the most the partner delivers alone on any test-family layout, so doing
nothing never counts as correct. The reference policy clears it on 6 of 10 layouts, so the
threshold marks competent play rather than a trivial result.

**Caveat:** the mentor rounds use practice layouts 0–3, and on the two corridor layouts (00 and 03)
doing nothing scores 4.0. On those two layouts the regression gate only checks that the student
doesn't fall below what the partner manages alone.

## Cost estimate for the real pilot

The dry run uses the mock model: its token counts are fixed placeholders (200 output tokens per
student turn, 3,000 per package). It does give the real number of calls:

| Calls | Count |
|---|---|
| Teacher solves | 9 |
| Teacher package writes | 1–3 |
| Mentor package writes | 2–6 |
| Haiku practice solves (C0 + C1 rounds) | 16 |
| Haiku regression-gate solves | up to 24 |
| Test solves (5 instances × 5 labels) | 25, of which 5 are Opus (D) |

The per-solve token sizes below are assumptions. Each solve has up to 5 turns, and the conversation grows with each turn's code.

Prices used: Opus 5.5 at $4 input / $20 output per million tokens, and Haiku 5.5 at $0.10 / $0.50.
No prompt caching is assumed, so these figures are upper bounds on input cost.

| Item | Low (4k out/turn) | Central (8k) | High (12k) |
|---|---|---|---|
| Opus solves (9 teacher + 5 D), per solve | $0.54 | $1.06 | $1.74 |
| Opus solves, total | $7.6 | $14.8 | $24.4 |
| Teacher + mentor package writes | $1.5 | $2.5 | $4.5 |
| Haiku solves (~65) | $0.8 | $1.3 | $2.0 |
| **Total** | **~$10** | **~$19** | **~$31** |

`config.pilot.yaml` now has `max_usd: 25` and the list prices in its `pricing:` block. That cap
covers the low and central estimates but not the high one. If the guard trips, the run aborts
partway through, most likely during the test run after the forge has finished. The cost is
dominated by Opus output, so if the first teacher solves come in near the high end, either
lower `effort.teacher` / `effort.competitor` or raise the cap before the test run.
