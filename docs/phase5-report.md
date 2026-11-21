# Phase 5: job-shop environment report

Date: 2026-11-21 · Branch: `phase-0-verify` · `uv run pytest`: **138 passed** (about 3 min; 29 new).

## What was built (`skillforge/envs/jobshop/`)

| File | Role |
|---|---|
| `api.py` | The only module policy code may import: `Problem` (static instance) and `SimState` (what has happened so far), plus `API_DOCS`. No heavy imports. |
| `generator.py` | Instances from two regimes, scenario realization (noise + breakdowns), instance validator. |
| `sim.py` | Event-driven simulator, the decision log and `replay`. |
| `rules.py` | EDD, SPT, WSPT, ATCS dispatching rules (baselines). |
| `reference.py` | Hindsight reference: CP-SAT plus the best rule, measured in the exact simulator, cached. |
| `reference_policy.py` | ATCS as a standalone `Policy` (the dry-run policy). Never shown to arms, teacher or mentor. |
| `env.py`, `driver.py` | `JobshopEnv` (the Environment protocol) and the sandbox drivers (scenarios, validators). |
| `b_docs_corpus/` | Generic textbook notes for B_docs: job-shop overview, dispatching rules, scheduling under uncertainty, discrete-event simulation. |

**Instances.**
- Each instance has 8–10 jobs on 4 machines. Each job has 3–4 operations, nominal times 4–20, and 3 setup families with sequence-dependent setups of 2–8.
- Releases, due dates and weights (1/2/4) are all public in the task spec.
- **Practice:** 10 instances (public seeds).
- **Test:** 10 from hidden seeds in a **shifted regime**: 2.5× the breakdown rate, longer repairs, noise σ 0.25 instead of 0.15, and tighter due dates. The regime parameters are never shown to policies; the task spec only says that noise and breakdowns vary between instances.

**Simulation.**
- When a machine is idle and up and has candidates, `Policy.choose(state)` is called (machines in index order).
- The policy returns a candidate job id, or `None` to wait for the next event.
- A breakdown pauses the running operation (preempt-resume).
- The policy sees no realized durations of running operations and no future breakdowns; a test checks this.
- These make a run invalid: an out-of-range id, a bool or float id, a crash, a timeout, or `None` when nothing else can ever happen. Numpy integer ids are accepted.

**Scoring.**
- As in Overcooked, the policy runs in the sandbox and its decisions are recorded. The parent replays them in a clean simulator; only the replay counts.
- Score = `1 − (WT − WT_ref) / max(WT_EDD − WT_ref, 1)`, clipped to [0, 1], with WT **summed over 3 scenarios**.
- Raw WT, per-scenario scores and references are all reported.

**Reference (`WT_ref`).** Per scenario, the minimum of:
- the best rule, simulated;
- the CP-SAT schedule.

CP-SAT details:
- It solves the realized scenario with hindsight: realized times, breakdowns as blocked intervals, setups via `AddCircuit`, hinted with the best rule.
- Its per-machine **order** is then replayed in the exact simulator, so `WT_ref` is always achievable under the true semantics. Its objective value, status and bound are recorded but never used for scoring, because the model is an approximation: an operation can't straddle a breakdown, and a setup may overlap one.
- It runs with `num_workers=1`, a fixed seed and a **deterministic** time limit (`cpsat_time_limit_s`), and is cached per (instance, scenario, limit).

**Trajectory** (for the web app): a Gantt chart of the realized schedule with breakdowns, due dates, completions and the references.

## Plugged into the harness without changes

- **No job-shop code was added to `harness/`, `arms/`, `forge/`, `llm/` or `sandbox/`.** The only edits there are two lines from fixes 1 and 2 below: `run_test.py` records the per-env hash, and `forge/skill.py` reads the per-env example floor. Both are generic config handling, not job-shop logic.
- The env is found by convention (`skillforge.envs.jobshop.Env`, from Phase 4).
- These all work on job-shop:
  - `run_test --dry-run` for every arm;
  - `run_practice --dry-run`;
  - a forge dry run, followed by a test dry run using its contexts.
- A test asserts that no shared package imports a concrete env.

## Verified

- **End to end:** the reference policy runs through the sandbox and replay; the replay matches; the trajectory is well-formed; EDD scores 0.
- **Invalid policies score 0:** idle-forever, out-of-range id, bool id, crash.
- **Replay is strict:** it reproduces runs exactly and rejects a tampered, truncated or padded decision log.
- **Generation:** deterministic; the regimes really shift; test instances carry no seed; the task spec doesn't reveal regime parameters.
- **Reference:** never worse than any rule, deterministic without the cache, and concurrent requests for the same scenario solve once (no temp-file collisions).
- **Policy code:** rules and the reference policy import only the public API; `api.py` has no heavy imports.
- **Validators** run on job-shop the same way as on Overcooked (`check(Policy, problem)`).

**Calibration** (dev seeds, practice instances): ATCS averages **0.42** (0.0 to 0.95 per instance). It loses to EDD on two instances.

## Problems found and fixed

1. **The preregistration hashed the whole `experiment` section,** so setting job-shop's `correct_threshold` for its own freeze would have invalidated the Overcooked freeze. Each env's freeze now hashes the shared settings plus **only that env's** entries (`ExperimentConfig.env_view`), with a test.
2. **`forge.example_min_score` was one number** (1.0) for both envs. On job-shop, 1.0 means "match the hindsight reference", so every job-shop skill would have been rejected. It's now per env: Overcooked 1.0, job-shop 0.1.
3. **A race in the reference cache.** Arms evaluating the same scenario at once wrote the same temp file, and one arm got an infrastructure error in the first dry run. Fixed with unique temp names and a per-key lock (one CP-SAT solve per scenario), with a test.
4. **Degenerate instances.** When EDD already has near-zero tardiness, the score's denominator is about 1 and the score becomes all-or-nothing. The generator now keeps an instance only if the best rule beats EDD by ≥ 20 on two check scenarios. Those scenarios are drawn from the generation seed, never an evaluation seed. This is selection, like the Overcooked validator, so disclose it.
5. **Per-scenario scores were too noisy.** A scenario where EDD is only 9 units worse than the reference clips a slightly-worse policy to 0. The fix is the ratio of sums over scenarios (see "Changes from the spec").

Fixes 1 and 2 touch shared, preregistered code and config. Overcooked isn't frozen yet, so nothing is invalidated.

## Changes from the spec

- **Reference** = min(CP-SAT order replayed in the simulator, best rule), not the raw CP-SAT objective (Phase 0 recommendation, made exact here).
- **Score** uses WT summed over the 3 scenarios, instead of a per-scenario mean, for statistical stability. Per-scenario values are still reported.
- **The policy constructor** receives the static `Problem`: `Policy(problem)` plus `choose(state)`, mirroring Overcooked's `Policy(layout)`.
- **Scenario count** (3) and **regime parameters** live in the env package (hashed with the job-shop freeze only), not in the shared config.

## Notes for running

- **Reference cost:** every (instance, scenario) needs a CP-SAT solve of up to `cpsat_time_limit_s` (60 s, single-threaded). That's about 120 solves for practice plus test, with dev and eval scenarios. They're cached after the first run, but the first `run_dev` on an instance can take minutes. Most instances solve to optimality in well under 60 s; lowering the limit to 20 s would change little. Set it before freezing job-shop.
- **`correct_threshold` for job-shop** must be set before its freeze. ATCS averages about 0.4.
- **Job-shop gets its own freeze** (`prereg/freeze.py --env jobshop`). It can be done at any time, independently of Overcooked.
