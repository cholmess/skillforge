# Phase 4: forge report

Date: 2026-11-21 · Branch: `phase-0-verify` · `uv run pytest`: **109 passed** (about 2 min; 15 new).

## What was built (`skillforge/forge/`)

| File | Role |
|---|---|
| `skill.py` | Skill package format, parsing from model output, writing, and `validate()`. |
| `author.py` | Shared authoring loop for teacher and mentor: one append-only conversation per version, and rejection reasons go back as feedback, up to `forge.max_attempts`. |
| `teacher.py` | Fable (role `teacher`) solves **every** practice instance with the shared solve loop, then compiles skill v1 from its own traces. |
| `mentor.py` | One practice round of Haiku + v_k, then Fable (role `mentor`) writes v_k+1. It must pass validation **and** the regression gate. |
| `traces.py` | The only way the forge reads run outputs. It refuses any path outside `runs/practice/`. |
| `run_forge.py` | Orchestrates the steps below and writes `contexts/<env>/forge.json`. |

`run_forge.py` runs, in order:
1. the teacher's solves and skill v1;
2. a copy of v1 to `C0/v1`;
3. 4 mentor rounds (v2..v5);
4. B_docs, cut to v5's token length.

**Skill package** (`contexts/<env>/C1/v<k>/`):
- `SKILL.md`;
- `validators.py`;
- `examples/*.py` (2–5) with optional `.md` notes;
- `manifest.json`: version, parent, token count, change log, validation report, gate result.

Models write packages as `<file path="...">` blocks; paths are restricted to that layout.

**Validation** (replaces a separate auditor). A package is rejected unless:
- every example passes the static check, is valid on every validation instance, and averages ≥ `forge.example_min_score` (1 soup) there, on dev seeds;
- `validators.py` defines a top-level `check`, passes the static check and runs without error on every example;
- the rendered package fits `forge.skill_max_tokens` (12,000).

**Validators, and how the student calls them.**
- `check(Policy, layout) -> list[str]` runs in the sandbox next to the student's policy, with the same restricted builtins and import allowlist.
- For skill arms, every `run_dev` also returns `validator_messages`. They never affect the score.
- The one-line explanation is part of the skill's context block, so the shared prompt text stays identical across arms.

**Mentor round k:**
1. Haiku + v_k (C1) and Haiku + v1 (C0) solve the fixed round subset (`forge.round_instances`: 6 generated + cramped_room + forced_coordination). C0 thereby gets the same practice; **only C1's traces go to the mentor.**
2. The mentor sees v_k in full plus a digest of the round: map, score, dev history with errors and validator messages, final policy.
3. **Regression gate (baseline vs candidate):** Haiku + candidate re-solves every round instance v_k solved (score ≥ `correct_threshold`) and must reach the threshold on each. A failure goes back to the mentor with per-instance scores.
4. After `max_attempts` failures, v_k+1 = v_k, marked `carried_forward` in its manifest, so snapshots v3/v5 always exist.

**Run safety:**
- A real forge refuses unless `prereg/<env>` is frozen and verifies, prices are set, and `contexts/<env>/` doesn't already exist.
- Every call is in `runs/calls.jsonl` with role teacher / mentor / student:C0 / student:C1, and `forge.json` sums the cost by role. That's the one-time cost "C0" for the break-even analysis.
- A dry run uses the mock model and writes contexts under `runs/dry_run/contexts/<run_id>/`, never to `contexts/`.

## Isolation (spec §4.4), enforced in code

- **Test seeds:** loaded only by `harness/run_test.py` (stack-checked, Phase 1). The forge never calls it.
- **Mentor input:** every read goes through `traces.practice_path`, which raises `IsolationError` outside `runs/practice/` (`..` escapes included).
- **Test:** `test_mentor_never_reads_test_outputs` plants bait in `runs/test/` and `runs/dry_run/test/`, spies on **every** `open()` and `Path.read_text()` during a full forge run, and asserts that nothing under `test/` was read and that every trace read was under `practice/`.
- **Separate directories per arm:** `C0/v1`, `C1/v1..v5` and `B_docs/`.

## Verified

- **Full forge dry run on Overcooked** (`run_forge --env overcooked --dry-run`, mock model, real sandbox):
  - the teacher solved all 13 practice layouts;
  - v1 passed validation on the first attempt;
  - all 4 mentor rounds ran C1 and C0 on the 8 round instances, each candidate passed validation and the regression gate, and v2..v5 were written;
  - B_docs was cut to 4,647 tokens against v5's 4,763.

  The mock writes the same package every time, so this checks the plumbing, not learning.
- **Forge → test chain:** a forge dry run followed by a test dry run that uses those forged contexts (`run_test(..., contexts_root=...)`) completes for every arm.
- **Package format:**
  - round-trips through parse and format;
  - rejects a missing SKILL.md, a wrong example count, and paths outside the layout such as `../evil.py` or `runs/test/x.py`;
  - strips code fences.
- **Gate behavior:**
  - an invalid mentor package is rejected on every attempt and the version is carried forward;
  - a regressing candidate gets gate feedback, and the next attempt is accepted;
  - C0 rows never count toward C1's gate.
- **Safety:** a real forge refuses without a verified freeze, and refuses to overwrite existing contexts.
- **Isolation:**
  - the spy test (below) passes;
  - the path guard rejects `runs/test`, `..` escapes, and the dry-run tree in a real run.

## Problems found and fixed

1. **A gate test that didn't test the gate.** Its "bad" mentor package failed *validation* first, so the gate was never reached. It's now split into a validation-failure test and a real gate test: the candidate regresses, the mentor gets the gate feedback, the second attempt passes, and the gate runs twice.
2. **Practice layouts were regenerated on every call.** Each generation validates layouts by simulation (seconds each), and the forge asks for the instance list many times. The list is now cached per env object.
3. **A test that could have spent money.** The "forge refuses without preregistration" test relied on the repo's `prereg/` being empty. Once you freeze, it would have proceeded to real API calls with the test prices. `run_forge` now takes `prereg_dir`, and the test points it at an empty directory.

4. **Adding job-shop would have broken an Overcooked freeze.** `make_env` (a shared, hashed file) needed a new branch, and the B_docs corpus lived under the shared `skillforge/arms/`. Now:
   - envs are discovered by convention (`skillforge.envs.<name>.Env`);
   - each env's corpus lives in its own package (`skillforge/envs/<env>/b_docs_corpus/`).

   Phase 5 then touches only `skillforge/envs/jobshop/`, which the Overcooked freeze doesn't hash.

## Changes from the spec

- **Validators are run automatically on each `run_dev`** for skill arms, rather than through a separate tool. That keeps the solve loop and its tool set identical across arms.
- **Mentor input** is v_k plus that round's C1 traces only. C0's round traces are recorded (and paid for) but not shown to anyone.
- **The regression gate** uses the preregistered `correct_threshold` per instance with 1 repeat, so it's noisy: a solved instance can fail by chance, which costs a retry. More repeats would make it stricter and cost more.
- **When the mentor fails** every attempt, the version is carried forward (recorded) instead of aborting the forge.
- **New preregistered config:** `experiment.forge` (`round_instances`, `validation_instances`, `example_min_score`, `max_attempts`, `skill_max_tokens`).

## Before a real forge (your steps; the order matters)

All forge code is now written, so this is the moment to freeze. Teaching must happen after the freeze, and any later edit to shared code would invalidate it.

1. Fill in `pricing` and `experiment.envs.overcooked.correct_threshold` in `config.yaml`, and review `experiment.forge`. All of it is preregistered.
2. Export `ANTHROPIC_API_KEY`. Consider raising `runtime.max_usd`: the default of $25 covers the whole ledger.
3. Freeze, verify and commit:
   ```bash
   uv run python prereg/freeze.py --env overcooked
   uv run python prereg/freeze.py --env overcooked --verify
   git add prereg config.yaml && git commit -m "Preregister overcooked"
   ```
4. Run the forge, then the test:
   ```bash
   uv run python -m skillforge.forge.run_forge --env overcooked
   uv run python -m skillforge.harness.run_test --env overcooked
   ```

Phase 5 (job-shop) only adds `skillforge/envs/jobshop/`, so it can be built after the Overcooked freeze without invalidating it. Job-shop gets its own freeze before its own forge.
