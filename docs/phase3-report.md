# Phase 3: harness and arms report

Date: 2026-11-21 · Branch: `phase-0-verify` · `uv run pytest`: **94 passed** (about 80 s; 18 new).

## What was built

| File | Role |
|---|---|
| `harness/prompts.py` | The shared system prompt, first user message and the two tools (`run_dev`, `submit`; strict schemas). Arms differ **only** in an optional `## Reference material` block at the end of the system prompt. |
| `harness/solve.py` | The shared solve loop. One model solves one instance using `run_dev` (dev seeds only), then `submit`. Returns code, dev-call history, usage, cost and the full transcript. It never sees an evaluation seed. |
| `harness/runner.py` | Batch execution: solve, then score the final code with `env.evaluate` on the evaluation seed. Writes `run.json`, `results.jsonl`, per-solve transcripts and (test only) replay JSON. |
| `harness/run_practice.py` | Arms on practice instances (public, fixed eval seed per instance). `run_practice()` is the entry point the forge will call in Phase 4. |
| `harness/run_test.py` | Arms on test instances. Real mode: checks the preregistration, prices and every arm's context before the first call; the full design only (no subsets). |
| `harness/dry_run.py`, `common.py` | Mock model for `--dry-run`, client setup, arm resolution. |
| `harness/build_b_docs.py` | Builds B_docs' context after the forge, cut to the token length of C1's last snapshot. |
| `arms/` | `ArmSpec`, per-arm context directories, skill rendering, the B_docs corpus and its builder. |

**Arms.**

| Arm | Model / effort | Context |
|---|---|---|
| A | Haiku 5.5 / medium | none |
| B_docs | Haiku 5.5 / medium | `contexts/<env>/B_docs/context.md` |
| C0 | Haiku 5.5 / medium | `contexts/<env>/C0/v1/` |
| C1 | Haiku 5.5 / medium | `contexts/<env>/C1/v{1,3,5}/` (one arm variant per snapshot: `C1@v1`, `C1@v3`, `C1@v5`) |
| D | Fable 5.2 / high | none |

Each solve is a fresh conversation, so Fable roles never share context.

**Solve loop rules** (from the Phase 0 API findings):
- `tool_choice: auto`, since forced tool choice returns a 400 on Fable 5.2. The prompt says when to call which tool.
- **Append-only history**: every response's full `content` is sent back unchanged. Editing earlier turns would invalidate the thinking blocks.
- Effort goes through `output_config.effort`. No `thinking` parameter is sent: adaptive thinking is the default on both models.
- `stop_reason: refusal` ends the solve. The result is invalid (0) and is not evaluated.
- **run_dev budget** = `max_tool_calls` (4). Calls over budget get an error result and don't run.
- **No submit:** one nudge, then the fallback order is: last ```` ```python ```` block in the final message → last `run_dev` code → none (invalid). `final_source` records which was used.
- **Truncation:** a `tool_use` cut off at `max_tokens` gets an error result asking for the code again.
- **Caching:** the system prompt (instructions + API docs + arm context) is identical across instances for an arm and is cached. The per-instance task spec is in the first user message.

**Results rows.** One per (arm, snapshot, instance, repeat): score, valid, error kind, final source, turns, dev scores, tokens, cost, context tokens.
- **Test rows contain no evaluation seeds.** Every arm and repeat on an instance uses the same hidden seed, so comparisons are paired.
- **API failures are recorded as `infra_error: true, score: null`,** so they can be rerun instead of being silently scored 0.
- **Spend guard:** hitting it stops the whole run.

## B_docs

**The corpus** (moved in Phase 4 to `skillforge/envs/overcooked/b_docs_corpus/`; about 2,700 tokens), written for this repo from general knowledge, with nothing distilled from traces:
1. an Overcooked-AI README;
2. textbook notes on multi-agent coordination;
3. grid path planning;
4. reactive agent architectures.

**Padding,** in order: the source of the env's policy API module, then docstrings of the allowed import modules (stdlib, then numpy), for tens of thousands of tokens.

**Length matching:** the corpus is cut at the longest paragraph prefix whose token count (student tokenizer, the free `count_tokens` endpoint, logged at cost 0) is ≤ the target, by binary search. B_docs is therefore never longer than the skill and is within one paragraph of it.

**Isolation tests:** the corpus contains nothing from the reference policy or the partner description beyond what every arm sees, and the `.md` corpus is now included in the preregistration hash.

## Verified

- **Acceptance test:** `run_test --dry-run` (1 instance × 1 repeat) completes for all arms. Every row is valid and scored through the real sandbox and replay, with replays and transcripts written, and D on Fable. A practice dry run does the same.
- **Loop properties:**
  - the history is a strict prefix across requests;
  - system prompt and tools are identical across turns;
  - the run_dev budget is enforced;
  - nudge and fallback order work;
  - a refusal is invalid and never evaluated;
  - a truncated tool call is handled;
  - `solve` never calls `evaluate`.
- **Arms differ only as designed:**
  - A and D send the same system prompt, messages and tools; only the model and effort differ;
  - C0's system prompt is A's plus the reference block.
- **Run safety:**
  - a real test run refuses without a verified freeze, refuses subsets, and refuses missing contexts;
  - the spend guard aborts a run and marks rows `infra_error`;
  - dry runs use their own ledger (`runs/dry_run/calls.jsonl`), never the real spend ledger.

## Problems found and fixed

1. **The mock transport recorded the live `messages` list,** so "history is append-only" tests passed trivially. It now snapshots each request.
2. **In-process replays weren't thread-safe.** The partner swaps numpy's global RNG state, and the harness evaluates in worker threads. Replays are now serialized with a lock; sandboxed policy runs, which are separate processes, still run in parallel (`runtime.eval_concurrency`, default 4).
3. **The preregistration hashed only `*.py`.** The B_docs corpus could have changed after freezing; `.md` files are now hashed.

## Changes from the spec

- **A `submit` tool** marks the final code, plus the documented fallback order. The spec only says "the final code is submitted".
- **C1 at test time is three arm variants** (`C1@v1`, `C1@v3`, `C1@v5`). Note that **C0 and C1@v1 have identical context** (both are skill v1), so their difference at test is pure sampling noise. That gives a free noise check, but it costs one extra Haiku arm. Dropping one of them would be a preregistration change, so I left both as the spec says.
- **B_docs padding** uses stdlib/numpy docstrings after the corpus. "API docstrings" in the spec is read as the policy API plus the allowed modules.
- **The skill validators are shown as source** in the context. How the student can *call* them (spec: "executable checks the student can call on its own code") is decided with the skill format in Phase 4. The likely route is running them inside `run_dev`.
- **Contexts live in `contexts/<env>/<arm>/`** and are written after the freeze by the forge. They're not part of the freeze; each run's `run.json` records every arm's context source, token count and sha256.

## Before any real run (your steps)

1. **Fill in prices** in `config.yaml` → `pricing`. Real runs refuse to start with nulls.
2. **Set `experiment.envs.overcooked.correct_threshold`.** The reference policy scores about 4–9 soups per episode on generated layouts (6 on the dry-run test layout).
3. **Set `ANTHROPIC_API_KEY`.**
4. **Freeze** with `uv run python prereg/freeze.py --env overcooked`, check with `--verify`, then commit `prereg/`.

Phase 4 (forge) changes code under `skillforge/forge/`, which is hashed. **Freezing before Phase 4 is built would invalidate the freeze**, so the freeze should happen after Phase 4's code is written and before the teacher runs.
