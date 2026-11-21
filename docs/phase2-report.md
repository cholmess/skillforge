# Phase 2: Overcooked environment report

Date: 2026-11-21 · Branch: `phase-0-verify` · `uv run pytest`: **76 passed** (about 37 s; 28 new).

## What was built (`skillforge/envs/overcooked/`)

| File | Role |
|---|---|
| `api.py` | The only module policy code may import. Immutable snapshots (`Layout`, `State`, `Player`, `Pot`), action constants (`N S E W STAY INTERACT`) and `API_DOCS`, the policy-facing documentation (exact interaction rules). No overcooked-ai or numpy imports. |
| `sim.py` | Trusted core: MDP from grid (onion-only order, 20 steps to cook), planner with a content-addressed cache, the fixed partner, `run_episode`, `replay`, trajectory frames. |
| `driver.py` | Sandbox driver: runs the policy for each episode seed and records its actions. |
| `env.py` | `OvercookedEnv`, implementing the Environment protocol: instances, `task_spec`, `api_docs`, `evaluate`, `dev_evaluate`. |
| `layouts.py` | Procedural generator (6 families), structural and empirical validator, package layouts. |
| `reference_policy.py` | Hand-written baseline (cook mode / feeder mode / yield-when-blocked). Used by the validator and the acceptance test; never shown to any arm, teacher or mentor. |

**Scoring.** The policy runs in the sandbox for 3 episode seeds and its actions are recorded. The parent **replays the actions in a clean simulator** and scores the replay: score = mean 3-onion soups delivered per 400-step episode. The child's own count is used only for a `replay_mismatch` flag. A crash, timeout, memory kill, rejected import or illegal action → invalid, score 0.

**Instances.**
- Practice: 8 generated layouts (corridor / ring / split) plus 5 package layouts (cramped_room, asymmetric_advantages, coordination_ring, counter_circuit_o_1order, forced_coordination with players swapped).
- Test: 10 layouts from the hidden seeds, using **test-only families**: split_narrow, split_corridor, corridor_long. 7 of 10 are forced-handoff maps vs 2 of 8 in practice. Test instance IDs and params never contain the seed.

**Trajectories.** One episode per evaluation: the grid plus 401 frames (positions, facing, held items, pot states, counter items, both actions, soups delivered), about 150 KB of JSON.

## Verified

- **Acceptance test:** the reference policy, run through the real sandbox on a *generated* split layout, scores > 0 (8.0 soups), the replay matches, and the trajectory is well-formed.
- **Reference policy + partner on package layouts:** cramped_room 8, asymmetric_advantages 12–14, coordination_ring 11, counter_circuit 8–9, forced_coordination 8.
- **All 6 generator families** produce valid layouts, deterministically (same seed → same grid).
- **The validator rejects:** an open border, missing stations, wrong players, a split map where the partner would have to give, and copies of package layouts.
- **Invalid policies score 0:** illegal string, tuple action, crash, timeout. An idle policy is valid with score 0.
- **The partner's randomness is private:** a policy consuming `numpy.random` doesn't change the partner's actions.

## Problems found and fixed

1. **The greedy partner sabotaged split maps.** When it has nothing reachable to fetch (waiting for a handoff), overcooked-ai's fallback walks to the nearest feature and interacts, and empty-handed at the pot that **starts cooking a 1–2 onion soup** worth nothing. forced_coordination scored 0 because of it. **Fix:** one guard, so the partner never starts an incomplete soup (otherwise unchanged; identical for every arm; stated in the task spec). Verified: 8 soups with the guard, 0 without.
2. **Planner setup took up to 77 s per layout.** Two causes:
   - Every counter was registered as a planner goal. Now only counters on the dividing wall are, which are the only ones the partner needs.
   - overcooked-ai keeps its planner-cache path in two module globals and loads through the one I hadn't moved, so it recomputed the motion planner ~400 times. Now both are moved.

   Result: 0.1–1.6 s per layout.
3. **macOS hid the editable-install `.pth` file** (uv re-creates it with the `hidden` flag; Python 3.11 skips hidden `.pth` files), so `skillforge` silently wasn't importable outside pytest. The project no longer relies on it: pytest sets `pythonpath`, `prereg/freeze.py` and the sandbox child put the repo root on the path themselves.
4. **Sandbox hardening.** Policy code could reach `os` through attribute chains, e.g. `import skillforge.envs...` without `as`, or numpy submodules. Python can't fully close this, so the OS layer now also:
   - **blocks process spawning;**
   - **blocks reading file contents anywhere in `$HOME`** except the repo and the Python install. Otherwise a policy could read e.g. `~/.ssh` and leak it through an error message that `run_dev` sends to the model.

   The static check also rejects dotted imports without an alias. Two macOS sandbox rule-language quirks were found and handled: path resolution needs metadata access, and a rule naming a specific operation beats a wildcard regardless of order.

## Changes from the spec

- **The partner is "GreedyHumanModel + incomplete-soup guard"** (finding 1), not the pure package agent.
- **The validator** is "structurally solvable given that only the policy can give, *and* reference policy + partner deliver ≥1 soup over 3 seeds", not "deliverable by the planner" (Phase 0 finding).
- **`correct_threshold` is per environment** (`experiment.envs.<env>.correct_threshold`): Overcooked scores are soup counts while job-shop scores are in [0, 1], so one shared number can't work.
- **The policy interface** is `Policy(layout)` + `action(state, agent_index) -> "N"|"S"|"E"|"W"|"STAY"|"INTERACT"` over our own immutable types, rather than raw overcooked-ai objects. That keeps the documentation small and the simulator out of the policy's reach.

## Notes for later phases

- **Validator selection bias:** a layout is kept only if the *reference policy* can score on it, so the test set excludes layouts our baseline can't solve. That's acceptable but should be disclosed. One test-family layout scored [0, 0, 1], so hard ones do get through.
- **`correct_threshold` for Overcooked** needs a number before freezing. For calibration, the reference policy gets about 5–9 soups on split/corridor layouts.
- **Trajectory size** is about 150 KB per replay, so 3 arms × 10 test layouts ≈ 4.5 MB. Fine for static hosting; it can be delta-encoded later if needed.
