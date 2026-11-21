# Phase 0: verification report

Date: 2026-11-21 · Branch: `phase-0-verify` · No harness code written. Only `pyproject.toml`, `uv.lock` and `.python-version` were added.

All findings below come from running the installed packages (throwaway probe scripts, not committed), not from memory.

## 1. Dependencies (what actually resolves)

| Package | Version | Note |
|---|---|---|
| Python | 3.11.18 | pinned via `.python-version` and `requires-python = ">=3.11,<3.12"` |
| overcooked-ai | 1.1.0 | latest on PyPI; GitHub master reports the same version |
| numpy | **1.26.4** | **must be <2**: overcooked-ai uses `np.Inf` (removed in NumPy 2); upstream `setup.py` pins `numpy<2.0.0` |
| scipy | 1.17.1 | **undeclared dependency** of the PyPI wheel (`planning/search.py` imports it) |
| ortools | **9.14.6206** | 9.15 requires numpy ≥2, so 9.14 is the newest compatible release |
| anthropic | 2.12.0 | |
| pydantic / pyyaml / pytest / pytest-asyncio | 2.14.4 / 6.0.4 / 9.2.0 / 1.5.0 | |

Harmless noise: overcooked-ai imports the unmaintained `gym` package, which prints a deprecation banner on import. Phase 1 should filter it.

## 2. Overcooked-AI: what exists

**Custom grid.** `OvercookedGridworld.from_grid(rows, base_layout_params={...})` works. Characters: `X` counter, `O` onion, `T` tomato, `P` pot, `D` dish, `S` serve, `1`–`9` player starts, space = floor. Pass `start_all_orders` and a unique `layout_name`.

**Stepping.** `OvercookedEnv.from_mdp(mdp, horizon=400, start_state_fn=...)`, then `env.step((a0, a1))` returns `(state, sparse_reward, done, info)`. A soup that matches the order gives 20; a soup that matches no order (e.g. 2 onions) is delivered for **0**. Score = sparse reward / 20.

**Actions.** `Action.ALL_ACTIONS = [(0,-1), (0,1), (1,0), (-1,0), (0,0), 'interact']` (N, S, E, W, STAY, INTERACT).

**State.** `OvercookedState` holds `players` (position, orientation, held_object), `objects` (pot/counter contents keyed by position) and `timestep`. `to_dict()` / `from_dict()` exist and can carry state across the sandbox boundary.

**Planner.** `MediumLevelActionManager.from_pickle_or_compute(mdp, params, force_compute=...)` takes 0.01–3.3 s per layout. Caveat: it **caches pickles inside site-packages keyed by `layout_name`**, so generated layouts need unique names (a grid hash) or `force_compute=True`, or a stale planner gets reused silently.

**Scripted agents.** `GreedyHumanModel(mlam)` is the only scripted "human model". `StayAgent`, `RandomAgent` and `FixedPlanAgent` also exist. The package ships its own `LayoutGenerator` (random rooms with no coordination bias), so we write our own generator.

**Speed.** A 400-step greedy × greedy episode runs in about 0.05–0.15 s in-process.

### Measured behaviour of the greedy partner (400 steps, seed 0)

| Layout | Greedy × greedy soups |
|---|---|
| cramped_room | 9 |
| counter_circuit_o_1order | 1 |
| coordination_ring | 0 |
| forced_coordination | 0 (same with counter goals enabled) |
| my custom 1-wide corridor grid | 0 |

Root causes, verified by tracing step by step:

1. **Corridor deadlock.** `auto_unstuck` only considers moves that would change position *if the partner stood still*. In a 1-wide corridor each agent's only such move is toward the other, so they collide forever. In the custom grid they were stuck from step 13 to 400.
2. **Receives but never gives.** With `counter_pickup` set to the counter locations, the partner does pick onions and dishes up from shared counters and cooks with them. Nothing in its decision logic ever *puts an item down* for the other agent.
3. **Onion-only.** `ml_action` asserts that the only order is a 3-onion soup. Tomatoes or any other recipe will crash it.
4. **Global RNG.** Unsticking uses `np.random`, so each episode needs `np.random.seed(seed)` for determinism.

## 3. Proposed §2.1 adjustments (Overcooked)

- **Partner:** `GreedyHumanModel` with `counter_pickup = counter_drop = counter_goals = all counters`, seeded via `np.random.seed(episode_seed)`, always player index 1. The policy controls index 0.
- **Recipes:** 3-onion soup only. No tomatoes.
- **What "forced handoff" means now:** every handoff must *originate from the policy*, and the policy must learn to yield in corridors. This is a real coordination test (adapting to a rigid partner), but it is asymmetric. The task spec and the writeup should state that.
- **Layout validator:** "deliverable by the planner" cannot mean greedy × greedy, which scores 0 on exactly the layouts we want. Replace it with:
  1. BFS reachability: every station type is reachable from at least one agent's region, and the regions share at least one counter where needed.
  2. A hand-written reference policy (built in Phase 2, also its end-to-end test) plus the greedy partner delivers ≥1 soup over 3 seeds.
- **Sandbox boundary:** do **not** do IPC on every step (400 steps × 3 seeds). Run the whole episode in the sandbox child, record the policy's action sequence, and have the parent **replay it in a clean env** to compute the score. The partner is deterministic given the seed, so replay is exact, and a policy that tampers with the env inside the child gains nothing. Replay also produces the trajectory JSON for the web app.
- **Planner cache:** use `layout_name = "gen_" + sha1(grid)` and keep planner pickles under `runs/cache/planners/`, not site-packages.

## 4. Job-shop / OR-Tools CP-SAT

Verified pattern: `NewIntervalVar` per operation, `AddNoOverlap` per machine, precedence via `Add(start >= prev_end)`, release dates as start lower bounds, **sequence-dependent setups via `AddCircuit` per machine** (a dummy node 0 plus `OnlyEnforceIf` arc literals), objective `Minimize(sum(w_j * T_j))` with `T_j >= C_j - d_j`, `T_j >= 0`.

| Instance (jobs × machines) | With setups (10 s, 8 workers) | Without setups |
|---|---|---|
| 8 × 4 | OPTIMAL in 0.2 s | OPTIMAL in 0.01 s |
| 12 × 5 | FEASIBLE: obj 231, bound 131 (large gap) | OPTIMAL in 1.0 s |
| 20 × 6 | FEASIBLE: obj 1368, bound 529 | FEASIBLE |

### Proposed §2.2 adjustments

- **Instance size** about 8–10 jobs × 4–5 machines, so the reference is usually optimal or near-optimal within 60 s.
- **The reference is "best known", not guaranteed optimal.** Define `wt_ref = min(wt_cpsat, best dispatch-rule wt)`, feed CP-SAT a hint from the best rule (`AddHint`), and record solver status and bound with every reference value.
- **Determinism:** CP-SAT with several workers is not reproducible. Use `num_workers=1` plus a fixed `random_seed`, or compute each reference once and cache it per (instance, eval seed) under `runs/cache/`.
- The score formula stays the same; the denominator becomes `max(wt_EDD - wt_ref, eps)`, clipped to [0, 1].

## 5. Anthropic SDK 2.12.0

Verified by introspection (no API calls):

- `Usage` fields: `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens` (plus `cache_creation`, `service_tier`, `speed`). That covers everything the cost logger needs.
- `messages.create` takes `model, max_tokens, messages, system, tools, tool_choice, thinking, output_config, cache_control, metadata, stop_sequences, …`. There is **no `temperature`** parameter, so per-arm sampling settings aren't a factor.
- Error classes for backoff: `RateLimitError`, `OverloadedError`, `InternalServerError`, `APIConnectionError`. The client retries twice by default; our wrapper sets `max_retries` and adds its own concurrency limit.
- Tools support `strict: true` (schema-valid `run_dev` arguments).

Model behaviour that affects the design (from the bundled Claude API reference, 2026-11):

- **Forced `tool_choice` (`any`/`tool`) returns a 400 on Fable 5.2.** The solve loop must use `auto` and say in the prompt when to call `run_dev` / submit.
- **Fable 5.2 thinking is always on.** Depth is set with `output_config.effort`. **Haiku 5.5 defaults to effort `medium`.** Set effort explicitly per role in `config.yaml` (proposal: one fixed effort for all Haiku arms, `high` for Fable) and preregister it.
- **Refusal fallbacks:** the usual advice is to enable server-side fallbacks on Fable, but here a fallback would answer with a *different model* and contaminate arm D. **I recommend leaving fallbacks off**, logging `stop_reason == "refusal"` and scoring it as invalid (0). This needs your decision.
- **Pricing (left blank in config, as the spec requires):** Haiku 5.5 is tiered (≤100K-token prompts vs. longer), so the config price schema needs a tier field. Cached reference prices as of 2026-11-03: Fable 5.2 $8 / $40 per M tokens (cache read $0.20); Haiku 5.5 $0.10 / $0.50 (≤100K) and $0.50 / $2.50 (above).
- **Credentials:** `ANTHROPIC_API_KEY` is unset and the `ant` CLI is not installed. Dry runs (Phase 3) will use a mock client; real runs need a key.

## 6. Sandbox on macOS (affects §1.3)

| Mechanism | Result on this Mac |
|---|---|
| `resource.setrlimit(RLIMIT_AS / RLIMIT_DATA)` | **fails** ("current limit exceeds maximum limit"); a 2 GB allocation went through uncapped |
| `sandbox-exec` with `(deny network*)` | **works**: a socket connect raises `PermissionError` |

Proposal: Phase 1 sandbox = subprocess under `sandbox-exec` (no network) + a `psutil` RSS watchdog that kills the child above the memory cap + wall-clock timeout + an import allowlist enforced by an AST pre-check and an import hook in the child. On Linux (CI/Docker) use `setrlimit` and `unshare -n` instead. Tests cover both backends where available.

## 7. Decisions needed from you

1. Refusal fallbacks for Fable: off, so arm D stays pure (recommended)?
2. Effort per role (e.g. Haiku arms `medium`, Fable roles `high`)?
3. OK with the asymmetric Overcooked task (the policy must make every handoff and yield in corridors)?
