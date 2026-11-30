### skill_20261130_212031/SKILL.md

---
name: skill_20261130_212031
description: For "write a Python Policy class" tasks on the skillforge stochastic job-shop dispatching environment (minimize total weighted tardiness, scored against EDD and a hindsight reference by ./verify.sh). Teaches the Problem/SimState attribute names so no probing is needed, the fact that the policy must track job progress and each machine's last family itself, and a verified plan-and-follow policy (many randomized ATC nominal schedules per decision, follow the best) that scores 0.67 on the practice instance. Apply when TASK.md mentions job-shop, dispatching, weighted tardiness, setup times, policy.py and verify.sh.
metadata:
  category: jobshop
  base_model: claude-haiku-5-5
  created: 2026-11-30T21:22:36
  trigger_keywords: [jobshop, job-shop, dispatching, policy.py, verify.sh, weighted tardiness, setup time, SimState, Problem, skillforge, ATC, EDD, scheduling, TASK.md]
---

# Domain Knowledge

## What went wrong last time
The student did reach PASS (score 0.670), but wasted about 15 verify runs:
1. It did not know the attribute names, so it probed them. Two probes were rejected by the static check (`dir`, then `__class__`).
2. It spent many runs tuning a single dispatch rule (ATC with one K). That tops out near 0.37, below the 0.5 threshold.
3. It tried a one-step greedy rollout, which scored 0.
4. Only "build many full plans, follow the best one" passed.

This skill gives the names and the working policy up front. Skip steps 1–3.

## API facts (found by probing through verify, not by reading the API source)
These names worked in the passing policy. The API module itself was never opened, because TASK.md forbids reading outside the folder.

- `problem.jobs` — iterable of job records.
- `problem.n_machines` — int. Machines are `0 .. n_machines-1`.
- `problem.setup_time(m, prev_family, next_family)` — setup time. Call it only when the machine has a previous family.
- Job record: `j.id`, `j.release`, `j.due`, `j.weight`, `j.family`, `j.ops`.
- Operation: `op.machine`, `op.nominal_time`.
- `state.candidates` — plain job ids (ints), not objects.
- `state.machine` — the idle machine asking for a decision.
- `state.time` — current time.
- `SimState` does NOT give job progress (which op is next) or the last family on each machine. The policy must track both from its own returned choices.

## Common Pitfalls
- Do NOT use `dir`, `getattr`, `setattr`, `eval`, `exec`, `open`, or any `__dunder__` attribute. The static check rejects the file and the score is 0.
- Do NOT `import random`. It is not an allowed import. Use `np.random.default_rng(12345)`.
- Do NOT return `None`. It gains nothing here and can make the run invalid if machines idle forever. Always return an id from `state.candidates`.
- Do NOT hard-code job ids, due dates or times from the table in TASK.md. Hidden instances differ. Read everything from `problem`.
- Do NOT open or search the API module or any path outside the task folder. TASK.md forbids it. The path shown inside `verify.sh` is also off limits.
- Do NOT spend runs tuning a single ATC rule. It scored 0 to 0.37.
- Do NOT use a one-step greedy rollout per candidate. It scored 0.
- A plain EDD policy scores exactly 0 by definition of the score.

## Correct Approach (plan-and-follow)
1. In `__init__`, copy all job data from `problem` into dicts. Create trackers: `next_k` (next op index per job), `ready` (time the job is ready), `free` (time each machine is free), `lastf` (last family per machine).
2. In `choose`, build 154 complete nominal-time schedules of all remaining work, starting from the tracked state (4 deterministic + 150 randomized).
3. Each schedule uses a Giffler-Thompson style loop: find the op with the earliest completion time, take its machine, collect the conflicting ops on that machine, pick one by an ATC priority `weight / p * exp(-slack / (K * pbar))` multiplied by lognormal noise.
4. Use K values `(0.25, 0.5, 1.0, 2.0)` and noise sigma `0.6`.
5. Keep the schedule with the lowest total weighted tardiness.
6. Return the first job in that schedule that runs on `state.machine` and is in `state.candidates`.
7. Update the trackers with the returned choice before returning.

## Key command patterns
- Score the policy: `./verify.sh`
- Success line looks like: `score 0.670103 (need 0.5): PASS`
- Per-scenario numbers are in the printed JSON under `metrics.weighted_tardiness` and `metrics.references`.
- Runtime is in `metrics.elapsed_s`. It must stay far below 60.

## Verification checklist
- [ ] `policy.py` defines `class Policy` with `__init__(self, problem)` and `choose(self, state)`.
- [ ] Imports are only `math`, `numpy`, and `skillforge.envs.jobshop.api`.
- [ ] No `dir`, `getattr`, `setattr`, `eval`, `exec`, `open`, no `__x__` names anywhere in the file.
- [ ] `choose` never returns `None` when `state.candidates` is non-empty.
- [ ] No job ids, due dates or times copied from TASK.md.
- [ ] `./verify.sh` prints `PASS` and `"valid": true`.
- [ ] `elapsed_s` is under 20.

# Step-by-Step

WARNING: Do not probe the API with `dir()` or `__class__`. Do not sweep K on a single ATC rule. Both cost many runs last time. Use the names and the policy below.

1. Run `cat TASK.md`. Confirm it is the job-shop dispatching task (`from skillforge.envs.jobshop.api import Problem, SimState`).
2. Run `ls`. If `policy.py` already exists, run `./verify.sh` first. If it prints `PASS`, go to step 7.
3. Write this exact content to `policy.py`:

```python
import math

import numpy as np

from skillforge.envs.jobshop.api import Problem, SimState

N_PLANS = 150
K_CHOICES = (0.25, 0.5, 1.0, 2.0)
NOISE_SIGMA = 0.6


class Policy:
    def __init__(self, problem: Problem):
        self.problem = problem
        self.fam = {}
        self.due = {}
        self.w = {}
        self.ops = {}
        self.release = {}
        all_times = []
        for j in problem.jobs:
            self.fam[j.id] = j.family
            self.due[j.id] = j.due
            self.w[j.id] = j.weight
            self.release[j.id] = j.release
            self.ops[j.id] = [(op.machine, op.nominal_time) for op in j.ops]
            all_times.extend(op.nominal_time for op in j.ops)
        self.pbar = (sum(all_times) / len(all_times)) if all_times else 1.0
        self.n_machines = problem.n_machines
        self.rng = np.random.default_rng(12345)
        # Tracked estimates of the real shop state.
        self.next_k = {jid: 0 for jid in self.ops}
        self.ready = {jid: float(self.release[jid]) for jid in self.ops}
        self.free = {m: 0.0 for m in range(self.n_machines)}
        self.lastf = {}

    def _setup(self, m, lastf, fam):
        if lastf is None:
            return 0.0
        return float(self.problem.setup_time(m, lastf, fam))

    def _apply(self, next_k, ready, free, lastf, jid, m, start):
        k = next_k[jid]
        _, p = self.ops[jid][k]
        setup = self._setup(m, lastf.get(m), self.fam[jid])
        end = start + setup + p
        free[m] = end
        ready[jid] = end
        lastf[m] = self.fam[jid]
        next_k[jid] = k + 1
        if next_k[jid] == len(self.ops[jid]):
            return self.w[jid] * max(0.0, end - self.due[jid])
        return 0.0

    def _plan(self, t0, k_scale, noise):
        next_k = dict(self.next_k)
        ready = dict(self.ready)
        free = dict(self.free)
        lastf = dict(self.lastf)
        total = 0.0
        decisions = []
        while True:
            pending = [jid for jid in self.ops if next_k[jid] < len(self.ops[jid])]
            if not pending:
                break
            info = []
            for jid in pending:
                k = next_k[jid]
                m, p = self.ops[jid][k]
                s = max(ready[jid], free[m], t0)
                setup = self._setup(m, lastf.get(m), self.fam[jid])
                info.append((s + setup + p, jid, m, s, setup, p, k))
            ect_star = min(i[0] for i in info)
            mstar = min((i for i in info if i[0] == ect_star), key=lambda i: i[1])[2]
            conflict = [i for i in info if i[2] == mstar and i[3] < ect_star]
            if not conflict:
                conflict = [i for i in info if i[2] == mstar]
            best = None
            best_val = None
            for ect, jid, m, s, setup, p, k in conflict:
                tail = sum(q for _, q in self.ops[jid][k + 1:])
                slack = max(self.due[jid] - (ect + tail), 0.0)
                val = (self.w[jid] / max(p, 1e-9)) * math.exp(-slack / (k_scale * self.pbar))
                if noise > 0.0:
                    val *= math.exp(noise * self.rng.standard_normal())
                if best_val is None or val > best_val:
                    best_val = val
                    best = (jid, m, s)
            jid, m, s = best
            decisions.append((jid, m, s))
            total += self._apply(next_k, ready, free, lastf, jid, m, s)
        return total, decisions

    def choose(self, state: SimState):
        cands = list(state.candidates)
        if not cands:
            return None
        m = state.machine
        t = float(state.time)

        plans = []
        for k_scale in K_CHOICES:
            plans.append(self._plan(t, k_scale, 0.0))
        for i in range(N_PLANS):
            k_scale = K_CHOICES[i % len(K_CHOICES)]
            plans.append(self._plan(t, k_scale, NOISE_SIGMA))
        total, decisions = min(plans, key=lambda pl: pl[0])

        best_id = None
        for jid, mm, s in decisions:
            if mm == m and jid in cands:
                best_id = jid
                break
        if best_id is None:
            order = {}
            for idx, (jid, mm, s) in enumerate(decisions):
                if mm == m and jid not in order:
                    order[jid] = (s, idx)
            best_id = min(cands, key=lambda jid: order.get(jid, (math.inf, 0)))

        start = max(t, self.ready[best_id], self.free[m])
        self._apply(self.next_k, self.ready, self.free, self.lastf, best_id, m, start)
        return best_id
```

4. Run `./verify.sh`.
5. Read the last line. Expected on the practice instance: `score 0.670103 (need 0.5): PASS`, with `"valid": true` and `elapsed_s` near 3.
6. If it does not print PASS, follow the matching case. Change one thing per run.
   - `error_kind` mentions a banned name or import: remove that name. Check the file for `dir`, `getattr`, `__`, `random`, `open`.
   - Error is an `AttributeError`: one attribute name differs in this instance. Read the name in the error message. Fix only that name. Do not use `dir` to look for it.
   - Valid but score below 0.5: set `N_PLANS = 300` and rerun. If still low, try `NOISE_SIGMA = 0.4`, then `NOISE_SIGMA = 0.8`. Keep the best.
   - Timeout or `elapsed_s` above 30: set `N_PLANS = 60` and rerun.
7. Stop tuning as soon as verify prints PASS.
8. Write the final report. Include all of these:
   - The exact last line of `./verify.sh`.
   - Per-scenario weighted tardiness versus `wt_ref` and `wt_edd`.
   - That `N_PLANS`, `NOISE_SIGMA` and `K_CHOICES` were tuned on 3 development seeds only, so the score on hidden instances is untested.
   - That the attribute names came from this skill and probing, not from reading the API source.
   - If `policy.py` already existed and passed unchanged, say that you did not write it.

# Feedback / Lessons

Rule: Use the attribute names listed in this skill. Do not probe with `dir()`, `getattr` or `__class__`.
Why: The static check bans them. Each rejected probe costs a verify run and scores 0. Last time two probes were rejected and five more runs were spent on name discovery.
How to apply: Use `problem.jobs`, `problem.n_machines`, `problem.setup_time(m, g, f)`, `j.id/release/due/weight/family/ops`, `op.machine/nominal_time`, `state.candidates/machine/time`. If one fails, fix only the name shown in the `AttributeError`.

Rule: Track job progress and each machine's last family inside the policy.
Why: `SimState` only gives `candidates`, `machine` and `time`. Without tracking, setup times and remaining work cannot be computed.
How to apply: Keep `next_k`, `ready`, `free`, `lastf` dicts. Update them in `choose` right before returning the chosen job id.

Rule: Start with plan-and-follow, not a single dispatch rule.
Why: Single-rule ATC scored 0 to 0.37 for every K tried. One-step greedy rollout scored 0. Plan-and-follow with 150 randomized plans scored 0.67.
How to apply: Paste the policy from Step 3. Do not write an EDD or plain ATC baseline first.

Rule: Never return `None` from `choose` when candidates exist.
Why: Idling forever makes the whole run invalid (score 0), and deliberate idling gave no benefit.
How to apply: Always return one id from `state.candidates`. Keep the fallback `min(cands, ...)` branch.

Rule: Use `np.random.default_rng(seed)` for randomness, with a fixed seed.
Why: `random` is not an allowed import. A fixed seed keeps verify deterministic, so score changes come from the edit just made.
How to apply: `self.rng = np.random.default_rng(12345)` in `__init__`, then `self.rng.standard_normal()`.

Rule: Stay inside the task folder.
Why: TASK.md says "Do not read or search files outside it". The API module path in `verify.sh` is outside the folder.
How to apply: Only run `cat TASK.md`, `ls`, edits to `policy.py`, and `./verify.sh`. Never `cat`, `find` or `grep` the paths shown in `verify.sh`.

Rule: Stop at PASS and report the limits honestly.
Why: The score rests on 3 development seeds. More tuning overfits those seeds and proves nothing about hidden instances.
How to apply: After PASS, make no further edits. In the report, state the score, the tuned parameters, and that hidden-instance performance is untested.
