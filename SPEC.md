# SkillForge — Kickoff prompt

You are building SkillForge v0: an experiment harness that tests one hypothesis.

Can a frontier model (Claude Fable 5.2) transfer a complex capability to a cheap model (Claude Haiku 5.5) so that the cheap model solves new problems close to the frontier model's level, at a lower cost per correct result?

This repo backs an accelerator application. Credibility comes from rigor: hidden tests, ablation controls, preregistration and honest cost accounting. Building fast matters, but never at the expense of those four.

Work in this order: Phase 0 (read-only verification) → Phase 1 → … → Phase 6. At the end of each phase, report what was built, what was verified and anything you had to change from this spec, then continue.

## 0. Ground rules

- Python 3.11, uv, anthropic SDK, pydantic, pytest, ortools, overcooked-ai. Frontend: Next.js (App Router) deployed on Vercel, reading static JSON only.
- Model IDs live in config.yaml: `teacher_model: claude-fable-5-2`, `student_model: claude-haiku-5-5`. Prices per million tokens also live in config.yaml and are left blank for the user to fill in. Never hardcode prices.
- Every API call goes through one client wrapper. The wrapper logs model, role, arm, phase, instance ID, seed, input/output/cache tokens, latency and computed cost to `runs/calls.jsonl`.
- A global spend guard (`max_usd` in config) aborts a run once it is exceeded. Every runner supports a `--dry-run` mode with tiny counts.
- Use async with a concurrency limit and retry/backoff on rate limits.
- Do not guess library APIs. Verify them in Phase 0.

## 1. Architecture

```
skillforge/
  config.yaml
  prereg/                 # frozen before any teaching happens
  envs/
    base.py               # Environment protocol
    overcooked/           # adapter, layout generator, partner, docs
    jobshop/              # generator, event simulator, OR-Tools baseline, docs
  sandbox/                # runs untrusted policy code
  llm/                    # client wrapper, cost logging, spend guard
  forge/
    teacher.py            # Fable solves practice instances, writes skill v1
    mentor.py             # Fable rewrites skill v_k -> v_k+1 from PRACTICE data only
    skill.py              # skill package format + validation
  arms/                   # A, B_docs, C0, C1, D
  harness/
    solve.py              # one model solves one instance (shared by all arms)
    run_practice.py
    run_test.py
  analysis/
  web/                    # Next.js app
  tests/
```

### 1.1 Environment protocol (`envs/base.py`)

```python
class Environment(Protocol):
    name: str
    def practice_instances(self) -> list[Instance]: ...
    def test_instances(self) -> list[Instance]: ...     # from hidden seeds; see §4
    def task_spec(self, inst: Instance) -> str: ...      # what the solver is told
    def api_docs(self) -> str: ...                       # interface the policy must implement
    def evaluate(self, policy_code: str, inst: Instance, seed: int) -> EvalResult: ...
    def dev_evaluate(self, policy_code: str, inst: Instance) -> EvalResult: ...  # different seed, used while solving
```

`EvalResult` holds a numeric score, `valid: bool`, error text, metrics and an optional trajectory for replay.

### 1.2 Policy as code (central design decision)

Models never act step by step. They write a Python policy that is then run in the simulator, so evaluation is free and deterministic.

- Overcooked: `class Policy: def action(self, state, agent_index) -> Action`
- Job-shop: an online dispatching policy: `class Policy: def choose(self, sim_state) -> job_id | None`

### 1.3 Sandbox (`sandbox/`)

- Policies run in a subprocess with a wall-clock timeout, a memory cap and no network.
- Imports are restricted to an allowlist: stdlib math/collections/heapq/itertools, numpy and the env's own state types.
- A crash, a timeout or an invalid action makes the result invalid, and an invalid result scores 0.

## 2. Environments

### 2.1 Overcooked-AI (`envs/overcooked/`)

- Use the overcooked-ai package. In Phase 0, verify the real APIs for gridworld creation from a custom grid, env stepping, the action set and the built-in scripted agents and planners. Use whatever exists; do not invent modules.
- Fixed partner: a scripted agent from the package (for example a greedy human-model agent) with a fixed seed, identical across all arms.
- Layout generator: procedurally generate new layouts that do not exist in the package or in papers. Bias them toward coordination-heavy structure (narrow corridors, shared counters, separated resources that force handoffs). Validate each layout: all stations are reachable and at least one soup is deliverable by the planner.
- Practice set: 8 generated layouts plus the standard package layouts. Test set: 10 generated layouts from hidden seeds, structurally distinct (for example, more forced handoffs).
- Score: soups delivered over a fixed horizon (e.g. 400 steps), averaged over 3 episode seeds.
- Export trajectories as JSON (grid plus per-step positions, holdings and pot states) for web replay.

### 2.2 Job-shop production (`envs/jobshop/`)

- Generator: jobs made of ordered operations across machines, with processing times, sequence-dependent setup times, release dates, due dates and weights.
- Hidden stochasticity at evaluation: machine breakdowns and processing-time noise are drawn from the evaluation seed. The policy sees only what has happened so far.
- Event-driven simulator that calls `Policy.choose` whenever a machine frees up.
- Baselines: EDD, SPT, ATC-style rules, plus an OR-Tools CP-SAT schedule solved offline on the realized instance. CP-SAT serves as a perfect-information reference.
- Score: `1 - (weighted_tardiness_policy - wt_cpsat) / max(wt_EDD - wt_cpsat, eps)`, clipped. Report raw weighted tardiness too.
- Practice set: 10 instances. Test set: 10 instances from hidden seeds with a regime shift (e.g. higher breakdown rate, tighter due dates).

## 3. Arms and the solve loop

### 3.1 Shared solve loop (`harness/solve.py`)

Every arm uses the same loop. Only the context differs.

- The system prompt holds the task spec and the env API docs, plus arm context (empty, docs or a skill package).
- The model writes Policy code. It can call one tool, `run_dev(code)`, which returns the `dev_evaluate` result: score and errors on a dev seed, never a test seed.
- The budget is at most N tool calls (config, default 4). The final code is submitted to `evaluate` on the hidden test seeds.

### 3.2 Arms

| Arm | Model | Context |
|---|---|---|
| A | Haiku | none |
| B_docs | Haiku | generic docs: env README and API docstrings, plus generic textbook material on coordination and dispatching. No strategy distilled from traces. Padded or trimmed to the token length of the final skill package. |
| C0 | Haiku | skill v1, fixed. Gets the same number of practice rounds as C1, but the skill is never rewritten. |
| C1 | Haiku | skill v1 → v5, rewritten by the mentor after each practice round |
| D | Fable | none. A cold competitor that never sees the teaching material. |

Fable sessions are separate per role: teacher, mentor and cold competitor never share context.

## 4. Forge: teacher, skill package, mentor

### 4.1 Skill package (`forge/skill.py`)

This is not a course. It is a compact package:

```
skills/<env>/v<k>/
  SKILL.md          # strategies, decision procedures, common failure modes
  validators.py     # executable checks the student can call on its own code
  examples/         # 2-5 worked policies with short annotations
  manifest.json     # version, parent, token count, change log
```

`skill.validate()` checks that every example runs in the sandbox and scores above a threshold on practice instances. A package that fails validation is rejected, and that replaces a separate auditor role.

### 4.2 Teacher (`forge/teacher.py`)

- Fable solves all practice instances with the shared solve loop. Traces are saved.
- Fable compiles skill v1 from its traces: which strategies worked, which failed and why.
- v1 is validated.

### 4.3 Mentor (`forge/mentor.py`)

For k = 1..4:

- Haiku plus skill v_k runs one practice round (a fixed subset of practice instances).
- The mentor receives only that round's practice traces, failures and scores, then writes v_{k+1}.
- v_{k+1} must pass validation and a regression gate: it cannot score worse on the practice instances that v_k solved (BreakPoint-style, baseline vs candidate).

Snapshots v1, v3 and v5 are frozen for testing.

### 4.4 Isolation (enforce in code, not by convention)

- Test seeds exist only inside `prereg/` and are read only by `run_test.py`.
- `mentor.py` builds its input exclusively from `runs/practice/`, and a test asserts that it never reads `runs/test/`.
- Each arm's skill and docs live in separate directories.

## 5. Preregistration (`prereg/`)

Before any teaching run, `prereg/freeze.py` writes:

- the config, generator code hashes, practice and test seeds, metrics, arms, N tool calls and the number of episode seeds;
- `prereg/MANIFEST.sha256`.

`run_test.py` refuses to run if the hashes no longer match. The user commits `prereg/` to git before teaching.

## 6. Runs, analysis and economics

- Test run: every arm × test instance × 3 repeats (for C1: snapshots v1, v3 and v5).
- Analysis (`analysis/`):
  - mean score per arm with a bootstrap 95% CI, paired by instance;
  - key contrasts: C1−A (uplift), C1−C0 (mentor value), C1−B_docs (beyond context), C1−D (gap to frontier);
  - the learning curve across snapshots v1, v3 and v5;
  - cost per correct result, where "correct" means score ≥ threshold in config;
  - break-even: `N* = ceil(C0 / (C_F − C_H))` for 100, 1,000 and 10,000 tasks. C0 is the one-time cost of teacher, mentor and practice. C_F and C_H are marginal costs per task for Fable and Haiku+skill. Report "no break-even" if C_H ≥ C_F or if the quality threshold is not met.
- Write `web/public/results.json` and `web/public/replays/*.json`.

Report results as they come out. Never describe a result as "superior" unless its CI excludes zero.

## 7. Web (`web/`)

Static Next.js on Vercel with three views:

- **Overview**: the hypothesis, the arms, preregistration info (hash plus commit) and the headline numbers with CIs.
- **Replays**: pick a test layout and watch Fable, Haiku+skill v5 and Haiku cold side by side on a canvas grid built from the trajectory JSON.
- **Economics**: score by arm, cost per correct result and the break-even chart.

No backend. Plain, legible design.

## Phases

- **Phase 0 — verify** (read-only, no code yet). Install the dependencies. Confirm the overcooked-ai APIs (custom grid, stepping, actions, scripted agents, planner) and the OR-Tools CP-SAT job-shop pattern. Report what exists, and how §2 should be adjusted to the real APIs.
- **Phase 1 — core.** Config, LLM wrapper with cost logging and spend guard, sandbox, Environment protocol, preregistration. Tests: the sandbox kills timeouts and blocks network and disallowed imports; costs are logged.
- **Phase 2 — Overcooked env.** Adapter, layout generator and validator, fixed partner, scoring, trajectory export. Test: a hand-written baseline policy runs end to end and scores > 0 on a generated layout.
- **Phase 3 — harness and arms.** Shared solve loop with run_dev, the five arms, and run_practice / run_test with `--dry-run`. Test: a dry run with 1 instance and 1 repeat completes for all arms.
- **Phase 4 — forge.** Teacher, skill package and validation, mentor with the regression gate, isolation tests.
- **Phase 5 — job-shop env.** Generator, simulator, baselines, CP-SAT reference, scoring, plugged into the same harness without changes to it.
- **Phase 6 — analysis and web.** Analysis scripts, results JSON and the Next.js app.

**Out of scope:** fine-tuning or weight updates, multi-agent teams or recruiting, LLM judges, any comparison with other methods, and any external network access from policies.

When Phases 1–3 are done, stop and tell the user so they can fill in prices, freeze `prereg/` and commit before any real teaching run.
