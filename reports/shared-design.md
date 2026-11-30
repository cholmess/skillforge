# Shared design for all five cases (Nov 30, 2026)

**For every owner and every owner's agent: read this before freezing.** It records which shared
settings every `config.<env>.yaml` must use, why, and what each owner has to do now. Written by
Person 2 (core PR owner), from the core follow-up PR.

## TL;DR

1. **Every `config.<env>.yaml` is an exact copy of `config.pilot.yaml`,** except that env's own
   block under `experiment.envs`, its own entries in `experiment.forge`, and `runtime.max_usd`
   (plan section 4). The shared settings are the ones in the table below.
2. **The shared design is Person 1's Overcooked design:** Fable teacher, 3 repeats, 4 mentor
   rounds, arm U.
3. **Budget: 100 USD per person, not per team** (agreed by everyone). Set `runtime.max_usd` below
   100, because UpSkill's spend (arm U) is billed to the same credits but is not in the ledger.
4. **The core PR (#6) changed hashed files after two freezes.** The Overcooked freeze on `main`
   and the forecast freeze on `env/forecast` no longer verify on current `main`. Forecast had not
   run its forge, so redoing that freeze costs nothing. **Overcooked is already forging from its
   frozen commit** (`28e61c2`, $14.68 spent at the time of `reports/overcooked_partial.md`), so its
   owner runs it from that commit. Re-freezing would throw away that spend. See Person 1 below.
5. **Teacher answers get cut off.** In the Overcooked forge, 5 of the first 9 Fable teacher calls
   hit `max_tokens` (32,000), so those answers were probably truncated. `max_tokens` is shared,
   so every case is exposed to this. It's for the group to decide before more forges start.
6. **Arm U needs an UpSkill skill per env, built before freezing.** `run_test` refuses a real
   run without `contexts/<env>/U/context.md`. Overcooked's build cost $0.79, from one room.

## The shared settings

| Setting | Value | Why |
|---|---|---|
| `teacher_model` (teacher, mentor, arm D) | `claude-fable-5-2` | The strongest model, so the test asks whether Haiku with a course gets close to the frontier. Overcooked and dedupe had already switched to it. |
| `student_model` | `claude-haiku-5-5` | The cheap model the hypothesis is about. |
| `max_tool_calls` | 4 | Matches the frozen Overcooked design. |
| `repeats` | 3 | Three test repeats per arm and instance, for paired bootstrap CIs. |
| `arms` | `[A, C0, C1, U, D]` | U = Haiku with a skill built by HKUDS UpSkill, an outside baseline to compare SkillForge's course against. `B_docs` is not run. |
| `mentor_rounds` / `skill_snapshots` | 4 / `[1, 3, 5]` | v1 to v5, with the learning curve sampled at v1, v3 and v5. |
| `sandbox.allowed_imports` | the 17 modules in `config.pilot.yaml` | **Exception to "Person 1's settings".** `config.overcooked.yaml` still lists the original 10. Invoices needs `re`, `json`, `decimal`, `datetime` and `statistics`; dedupe needs `unicodedata` and `difflib`. Overcooked must add all 7 too, or the shared section differs. |
| `forge.teacher_instances` | per env (see below) | Not a shared value: each env's entry is hashed only into that env's freeze. Overcooked has no entry, so its teacher solves every practice instance, as in its config. |

**Why one design:** analysis compares cases side by side (C1 as a share of D, cost per correct
result). If the cases ran different teachers, repeat counts or arms, those numbers would not be
comparable. Before this PR, `main` held three different designs (`config.pilot.yaml`,
`config.dedupe.yaml` and `config.overcooked.yaml`). Person 1's was the only one already frozen and
running (arm U imported, forge under way), so it became the shared one.

**What owners still choose per env:** their env block (`n_practice`, `n_test`,
`correct_threshold` and so on), their `forge.round_instances`, `validation_instances` and
`teacher_instances` entries, and `runtime.max_usd`. None of these affects another env's freeze.

## Cost under this design

Estimate for one case with 6 teacher solves and `n_test` 5. It uses the measured per-solve cost
from `docs/pilot-report.md`, doubled because Fable costs twice Opus per token.

| Item | Central | Range |
|---|---|---|
| Fable teacher solves (6) | ~$13 | $6–21 |
| Fable arm D solves (`n_test` × 3 repeats = 15) | ~$32 | $16–52 |
| Fable package writes (v1 + 4 mentor rounds) | ~$8 | $5–15 |
| Haiku solves (all student arms, rounds, gate) | ~$4 | $3–6 |
| **Total** | **~$57** | **$30–94** |

Arm D grows with `n_test` at about $2 per instance and repeat. At `n_test` 10 the central estimate
is about $90, which leaves no room for UpSkill inside 100 USD. Size `n_test` with that in mind.

## What each owner does now

Run every command from your env's branch, rebased on `main` after this PR merges.

**Every owner (all envs):**
1. Rebuild your `config.<env>.yaml` as a copy of `config.pilot.yaml`. Then put back only your env
   block, your `experiment.forge` entries and `runtime.max_usd`.
2. Check it: `uv run python scripts/checks/config_identity.py` (Person 5's check) must report your
   file IDENTICAL to `config.pilot.yaml` in the shared section. The check predates
   `forge.teacher_instances` and counts it as shared. If you change only your own entry there, it
   reports a difference that is fine. (Person 5: adding `("forge", "teacher_instances")` to
   `PER_ENV` would fix this.)
3. Build arm U before freezing: `uv run python scripts/upskill_kit.py make --env <env>`, then
   follow the README it writes, then `audit` and `import`.
4. Freeze: `uv run python prereg/freeze.py --env <env>`, then commit `prereg/<env>/`.

**Person 1 (Overcooked):** your forge is already running from the frozen commit `28e61c2`, so
keep running everything (forge and test) from a checkout of that commit. On current `main` the
freeze no longer verifies (13 hashed items changed, see `reports/checks.md`), and
`config.overcooked.yaml` does not load, because it has no `forecast`, `invoices` or `dedupe`
blocks. Re-freezing on `main` would discard the forge spend, so don't. For the final report,
declare that:
- Overcooked ran on the pre-core-PR code, without incremental prompt caching, so its token costs
  are higher than the other cases' for the same work;
- its sandbox allowed only the original 10 imports. That doesn't matter for Overcooked policies,
  but the shared `experiment` section then differs from the pilot's in that one field.

If the group would rather have every case on one code version, the only alternative is to
re-freeze on `main` and forge again, which costs about another $15–30.

**Person 3 (forecast):** your freeze on `env/forecast` was made against your own edits to shared
files, which `main` now replaces. Rebase on `main`, keep `main`'s version of every shared file
(`config.py`, `envs/__init__.py`, the CLIs, `analysis/build.py`, `pyproject.toml`, `uv.lock`), drop
`prereg/forecast/`, rebuild `config.forecast.yaml` (keep your `correct_threshold: 0.65`) and freeze
again. `ForecastConfig` on `main` has exactly your fields (`n_practice` 10, `n_test` 10,
`correct_threshold`).

**Person 4 (invoices):** `InvoicesConfig` on `main` has `n_practice` 10, `n_test` 10,
`batch_size` 25 and `correct_threshold`, matching what your env reads. Create
`config.invoices.yaml` from the pilot config, set your threshold, then build arm U and freeze.

**Person 5 (dedupe):** `config.dedupe.yaml` was built from the earlier pilot (Opus, 3 tool calls,
1 repeat, 2 mentor rounds, no U) with only the teacher switched. Rebuild it from the new pilot.
Your `max_usd` is 100, so lower it to leave room for UpSkill.

**Person 2 (job-shop):** see `reports/jobshop-plan.md`.

## Rules that still hold

- Nobody edits shared, hashed files (plan section 3). A core bug is announced to the group before
  it is fixed, because it forces every freeze to be redone.
- `runs/` and its ledger are per machine. Check the spend with `scripts/checks/budget.py`, and stop
  if a forge passes 70% of your cap.
