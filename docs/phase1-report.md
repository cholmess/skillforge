# Phase 1: core report

Date: 2026-11-21 · Branch: `phase-0-verify` · `uv run pytest`: **48 passed** (about 8 s).

## What was built

| Piece | Where | What it does |
|---|---|---|
| Config | `config.yaml`, `skillforge/config.py` | Three sections: `experiment` (frozen by prereg), `runtime` (spend cap, concurrency, paths) and `pricing` (left blank for you). Typed with pydantic; unknown keys are rejected. |
| LLM wrapper | `skillforge/llm/client.py`, `pricing.py`, `mock.py` | One async `LLMClient.create(ctx, **params)` for every call: concurrency semaphore, exponential backoff with jitter on 429/529/5xx/connection errors (honours `retry-after`), cost from config prices (including the Haiku long-context tier), one JSON line per call in `runs/calls.jsonl`, global spend guard. Streams under the hood. A mock transport serves dry runs. |
| Sandbox | `skillforge/sandbox/` | AST pre-check, then a subprocess under `sandbox-exec` (macOS) or `unshare -rn` (Linux): no network, writes only to a temp dir, no reads of `prereg/` or `runs/`, minimal env (no API keys), wall-clock timeout, RSS watchdog, restricted builtins and an import allowlist in the child. Results come back over a private fd, tagged with a nonce. |
| Environment protocol | `skillforge/envs/base.py` | `Instance`, `EvalResult` (with `EvalResult.invalid(...)` scoring 0) and the `Environment` protocol. |
| Preregistration | `skillforge/prereg.py`, `prereg/freeze.py` | Per-env freeze: `frozen.json` (experiment config, arms, seeds, analysis plan, code hashes), `test_seeds.json` (cryptographically random, disjoint from practice seeds) and `MANIFEST.sha256`. `verify()` recomputes everything. |
| Test gate | `skillforge/harness/run_test.py` | `check_preregistration()` refuses on any mismatch. The full runner comes in Phase 3. |

## What was verified (tests)

- **Sandbox:** kills an infinite loop at the timeout (1.5 s limit → 1.53 s); kills a memory hog (200 MB cap); blocks the network at the OS level, even for trusted code that imports `socket` itself; rejects `os`/`socket`/`subprocess`/`importlib`/`urllib` statically, and `os`/`socket`/`ctypes` at runtime with the static check bypassed; rejects `eval`, `getattr`, `open` and dunder escapes; keeps `ANTHROPIC_API_KEY` out of the child; can't read `prereg/`; a policy that prints a fake result line can't forge one; crashes return a traceback limited to policy frames.
- **Costs:** every logged field matches (model, role, arm, phase, instance, seed, all four token counts, latency, cost, stop reason, attempts); long-context pricing tier; null cost on dry runs with blank prices; real runs refuse to start with blank prices.
- **Spend guard:** aborts on the call after the cap is crossed, and the blocked call never reaches the API; it counts spend from earlier runs in the ledger.
- **Retries:** backoff grows between attempts; gives up after `max_retries` and logs the error; no retry on non-retryable errors. The concurrency limit holds (peak = 3 with 12 calls queued).
- **Prereg:** detects a changed source file, an added file, a changed experiment config and tampered seeds; pricing/runtime changes are allowed; test seeds load only via `run_test.py`; a static check confirms no other module references the seed loader.

## Changes from the spec (and why)

1. **Package layout:** code lives in `skillforge/<envs|llm|sandbox|…>`, with `config.yaml`, `prereg/`, `runs/`, `web/` and `tests/` at the repo root. This avoids top-level modules named `envs` and `llm`.
2. **`test_instances(test_seeds)` takes the seeds as an argument.** Envs never read `prereg/`; only `run_test.py` holds the seeds.
3. **One freeze per env** (`prereg/<env>/…` instead of a single `prereg/MANIFEST.sha256`). Job-shop is built in Phase 5, *after* the Overcooked freeze; a single freeze would either miss it or break when it's added. Shared code (sandbox, llm, harness, arms, forge) is hashed in each freeze, so Phase 5 must not change the harness, as the spec already requires.
4. **Only the `experiment` section of config is frozen.** Prices and the spend cap can change after freezing without invalidating it.
5. **Import allowlist adds `functools, typing, dataclasses, enum, bisect`** to the spec's list. They have no side effects, and rejecting `from typing import List` would turn harmless code into invalid results. This is configurable and gets frozen.
6. **`correct_threshold` starts as `null`** and freezing refuses until you set it, because it is a preregistered decision.

## Known limits

- **Memory kills overshoot slightly:** the watchdog polls every 20 ms (about 255 MB at kill time against a 200 MB cap). Linux additionally gets a hard `RLIMIT_AS`.
- **Python is not a security boundary.** The in-process guards are hygiene plus readable feedback; the OS sandbox is the real boundary. Phase 2 adds result replay outside the sandbox (from the Phase 0 report), so a policy can't inflate its own score.
- **Cap overshoot:** the spend guard can overshoot by at most the calls already in flight (≤ `concurrency`) when the cap is crossed.
- **Not tested here:** the Linux `unshare` backend (no Linux machine available). It is implemented and the tests skip cleanly when no backend is present.
