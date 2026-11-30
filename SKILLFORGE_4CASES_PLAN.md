# SkillForge: four use cases in parallel (Nov 27–30, 2026)

Goal: reach the Monday Nov 30 hackathon with the hypothesis tested in 4 different domains, with 4 people working in parallel without stepping on each other. This plan is written against the real repo (`cholmess/skillforge`, branch `main`).

**Hypothesis:** a cheap model (Haiku 5.5) with a course forged by an expensive model, plus a mentor that corrects its real mistakes, reaches quality close to the expensive model, faster and at a fraction of the cost.

**Success criterion (frozen in the prereg):** C1 (Haiku with course and mentor) reaches **90% or more** of D's quality (expensive model, no course) at **30% or less** of its cost per correct result.

---

## 1. What already exists in the repo (not rebuilt)

- **Full harness:** arms A, B_docs, C0, C1, D; forge (`forge/`), mentor, runner, analysis with bootstrap, cost per correct result and break-even (`analysis/economics.py`).
- **Sandbox** with bubblewrap + seccomp. Policy code runs there.
- **Per-env preregistration** (`prereg/freeze.py`, `skillforge/prereg.py`): freezes the design and the hashes, and `run_test` refuses to run if anything changed.
- **Two envs already built:** `overcooked` and `jobshop`. Job-shop is finished (stochastic, minimizes weighted tardiness, with a CP-SAT reference), with no changes to harness, forge or sandbox.

**Env contract:** every env receives **policy code** (`class Policy`), runs it in the sandbox and returns a score in **[0, 1]**. An invalid output (crash, timeout, forbidden import) scores 0. The protocol is in `skillforge/envs/base.py`: `practice_instances`, `test_instances(test_seeds)`, `task_spec`, `api_docs`, `evaluate`, `dev_evaluate`.

**Decision in this plan:** all 4 cases use that same contract. Invoices are also solved as code (`Policy.extract(text) -> dict`, a parser that Haiku writes), not as per-document inference. This way the harness is not touched. The trade-off: it tests "Haiku learns to write an extractor that is robust to new templates", not "Haiku extracts each invoice with the course in context". The latter would need a new mode in the harness, which does not fit before Monday.

---

## 2. Cases and owners

| # | Case | Owner | Status | Score 0 | Score 1 |
|---|------|-------|--------|---------|---------|
| 1 | Overcooked | Person 1 | built | the env's naive policy | the env's reference |
| 2 | Job-shop | Person 2 | **built** | EDD rule | best of CP-SAT with hindsight and the best rule |
| 3 | Demand forecasting | Person 3 | to build | naive seasonal baseline | gradient boosting with the right features |
| 4 | Invoices | Person 4 | to build | simple regex extractor | ground truth, known by construction |
| 5 | Customer dedup + cross-case checks | Person 5 | to build | exact match on lowercased email | ground truth, known by construction |

- **Person 1** runs Overcooked and coordinates the final report.
- **Persons 2, 3 and 4 carry the same weight.** Each has a build task of similar size and then runs their case end to end, on the same calendar:
  - **Person 2:** the core PR (section 3), which touches as many files as a new env, plus job-shop, which is already built and only needs to be frozen, forged and run.
  - **Person 3:** build the forecasting env and run it.
  - **Person 4:** build the invoices env and run it.
- **Person 5** builds a small dedup env and runs it, plus the cross-case checks (sections 6.5 and 6.6).

---

## 3. Key rule: shared files are hashed

The prereg includes the shared code in its hash: `skillforge/__init__.py`, `config.py`, `prereg.py`, `envs/__init__.py`, `envs/base.py`, `sandbox/`, `llm/`, `harness/`, `arms/`, `forge/`, `analysis/`, and the `experiment` section of `config.yaml` (the shared values plus the env's own entries).

Consequence: **if anyone changes any of those files after an env has been frozen, that env no longer verifies and `run_forge` / `run_test` refuse to run.** Therefore:

1. **All core changes go in a single PR, before anyone freezes.**
2. After that PR, nobody edits shared files. A core bug is announced to the group before it is fixed, because it forces a re-freeze.
3. The `experiment` hash is **per env**: changing one env's `correct_threshold` or instances does not invalidate the others.

### Core PR (Person 2, target Friday 16:00)

1. Register the 4 envs: `ENV_NAMES` in `skillforge/envs/__init__.py`, the `--env` `choices` in `harness/run_test.py`, `run_practice.py` and `forge/run_forge.py`, and the `ENVS` list in `analysis/build.py`.
2. `skillforge/config.py`: `ForecastConfig` and `InvoicesConfig` models (`n_practice`, `n_test`, `correct_threshold`, plus whatever is specific to each case) and their fields in `EnvsConfig`. The model is strict: without this, the new YAML entries do not load.
3. `config.yaml` and `config.pilot.yaml`: the `forecast` and `invoices` entries in `envs`, `forge.round_instances` and `forge.validation_instances`, with `correct_threshold: null`.
4. `experiment.sandbox.allowed_imports`: add `re`, `json`, `decimal`, `datetime` and `statistics`. Invoices cannot be written without `re`.
5. The cost changes from `SKILLFORGE_COST_AND_DEMO.md`, Part 1 (incremental cache in `llm/client.py`, bounded teacher instances, `max_tool_calls` 3). In `main`, `config.pilot.yaml` has `max_usd: 25`; lower it to **10** for Overcooked.
6. `scikit-learn` as a dev dependency in `pyproject.toml` and `uv.lock` (the forecasting reference needs it; the sandbox only has numpy).

Until that PR lands, Persons 3 and 4 develop in their own folders as usual: `skillforge/envs/<env>/` is not hashed, and neither is `tests/test_<env>.py`.

---

## 4. Anti-collision rule: one directory per person

| Person | Writes only in |
|--------|----------------|
| 1 | `skillforge/envs/overcooked/`, `scripts/aggregate.py` and `reports/summary.md` |
| 2 | the core PR, `skillforge/envs/jobshop/` and `tests/test_jobshop.py` |
| 3 | `skillforge/envs/forecast/`, `tests/test_forecast.py` |
| 4 | `skillforge/envs/invoices/`, `tests/test_invoices.py` |
| 5 | `skillforge/envs/dedupe/`, `tests/test_dedupe.py`, `scripts/checks/` and `reports/checks.md` |

Each person also has their own `config.<env>.yaml` (an exact copy of `config.pilot.yaml` where only their env block and `runtime.max_usd` change) and their own `reports/<env>.*` files.

- Run with `SKILLFORGE_CONFIG=config.<env>.yaml`.
- Before reporting, Person 1 compares the shared `experiment` sections of the 4 files to confirm they are identical. If they differ, the results are not comparable.
- `prereg/<env>/` and `contexts/<env>/` are already per-env folders, so they do not collide.
- `runs/` is git-ignored and the ledger (`runs/calls.jsonl`) is **per machine**. `runtime.max_usd` is each clone's cap. For the final report, each person delivers their compressed test-run folder and uploads it to the team's shared folder (or `git add -f results/<env>/`). Person 1 collects them on one machine and runs `analysis/build.py` once.
- Branches: `env/overcooked`, `env/jobshop`, `env/forecast`, `env/invoices` and `core/main-prep` (Person 2 only). Commits prefixed with `[env]`.
- `main` receives merges at 13:00 and 21:00, always with `git rebase main` and a green `uv run pytest` first.

---

## 5. How to build a new env (cases 3 and 4)

Start by copying `skillforge/envs/jobshop/`, which is the smallest and cleanest example (13 to 181 lines per file):

| File | Role |
|------|------|
| `api.py` | The only module the policy may import: the input objects and `API_DOCS`. No heavy imports. |
| `generator.py` | Instances from two regimes: **practice** (public seeds) and **test** (shifted regime, hidden seeds). |
| `reference.py`, `reference_policy.py` | Reference (score 1) and a reference policy for the dry run. Never shown to the arms, the teacher or the mentor. |
| `driver.py` | Drivers that run inside the sandbox. |
| `env.py` and `__init__.py` | `Env` class implementing the protocol. Discovered by convention: `skillforge.envs.<name>.Env`. |
| `tests/test_<env>.py` | Env tests, including one that checks that `task_spec` and `api_docs` do not contain the ground truth or the reference. |

**Protocol rules:**
- The policy is `class Policy` (the sandbox requires it) and may only import the allowed modules and `api.py`.
- The score is in [0, 1] and is clipped on every code path. An invalid output scores 0 and `evaluate` never raises.
- The `params` of a test instance never contain its seed.
- `dry_run_policy_code()` returns the reference policy for `--dry-run`.

---

## 6. Per-case detail

### 6.1 Overcooked (Person 1)

Already built, and its `config.pilot.yaml` is in `main` (arms A, C0, C1, D; `mentor_rounds` 2; `correct_threshold` 3.5). Spend cap: **10 USD**. The cost changes are applied by the core PR (Person 2). Person 1 owns the final report.

### 6.2 Job-shop (Person 2)

Already built: 8 to 10 jobs on 4 machines, family-dependent setup times, noise in processing times and machine breakdowns. The test uses a harder regime (2.5x more breakdowns, more noise and tighter due dates). Score: `1 − (WT − WT_ref) / max(WT_EDD − WT_ref, 1)`, clipped to [0, 1].

Since the env does not have to be built, Person 2's load is the core PR (section 3). For job-shop only the operational steps remain:
1. Set `correct_threshold` (calibrated with the reference policy and EDD).
2. Freeze, forge and run the test, in that order.

Job-shop has its own tests (29) and uses nothing from the harness that is not already tested.

### 6.3 Demand forecasting with censored sales (Person 3)

**Task:** the policy receives 2 years of daily sales and the future promotion calendar, and returns the forecast for the next 28 days.

**Sandbox constraints (`timeout_s` 60, `memory_mb` 1024, numpy only):**
- **Scale:** 40 products × 5 stores × 2 years (about 150 thousand points), not 300 × 20. With more data the policy does not run within the limit.
- Data arrives as numpy arrays through `api.py`, not as a pandas DataFrame.
- The reference (score 1) is trained **outside** the sandbox with scikit-learn gradient boosting and cached, as `jobshop/reference.py` does.

**Generator (hidden seed):** latent demand = base × weekly and yearly seasonality × promotion lift × price elasticity × trend, with negative binomial noise. A stock policy creates stockouts: sales = minimum of demand and stock.

**Planted traps:**
1. Censored sales: zeros caused by stockouts are not zero demand.
2. A column that leaks the future (for example `restock_qty`, decided after seeing demand).
3. Cold start: 15% of products launched in the last 30 days.
4. In the **test regime**: a price increase, a store closure and more stockouts.
5. Random validation misleads; only temporal validation gives an honest estimate.

**Score:** `1 − (WAPE − WAPE_ref) / max(WAPE_naive − WAPE_ref, ε)`, clipped to [0, 1]. As a secondary metric in `EvalResult.metrics`, the gap between the error the policy declares and the real one, which exposes use of the leaking column.

### 6.4 Invoices (Person 4)

**Task:** the policy receives the text of an invoice and returns a dict: vendor, number, ISO date, currency, line items (description, quantity, unit price, tax rate, line total), subtotal, taxes, total and `flags`. Interface: `Policy.extract(text) -> dict`.

**Instance:** a batch of about 25 invoices. The policy runs inside the sandbox on each one.

**Generator:** 30 vendor templates, so that the build effort is similar to forecasting. Templates 0 to 19 belong to the practice regime (the ones the teacher sees) and templates **20 to 29 exist only in the test**, with more OCR noise and more planted errors.

**Variations:**
- mixed number formats (1.234,56 versus 1,234.56) and ambiguous dates that depend on the vendor's locale;
- several tax rates, line and global discounts, and reverse charge;
- credit notes with negative amounts, line items split across two rows and foreign currency with the exchange rate in the footer;
- OCR noise (O for 0, l for 1, misaligned columns).

**Planted errors (10%):** totals that do not add up or a duplicate number. The policy must mark them in `flags` and not silently correct them.

**Score:** per-field F1 with amounts exact to the cent, plus precision and recall of the `flags`, combined into a value between 0 and 1. The reference is the ground truth known by construction; the baseline is a simple regex extractor, reported as context. The ground truth never appears in `task_spec`, in `api_docs` or in the `params` visible to the solver.

**What the course should teach:** locale rules, arithmetic checks and when to flag instead of guess. The package's `validators.py` can carry the sum check.

### 6.5 Customer dedup / entity resolution (Person 5)

**Task:** the policy receives a CRM export (name, email, phone, address, company, `created_at`, `source_system`, `legacy_customer_id`) and decides which records are the same real-world customer. Interface: `Policy.resolve(records) -> dict` with `clusters` (record id to cluster id) and `flags` (record pairs it considers ambiguous).

**Scale (kept small on purpose):** about **1,000 records per instance**. Comparing all pairs is roughly 500 thousand comparisons, which is too slow in pure Python within `timeout_s` 60. The policy has to use blocking (only compare records that share a key, for example a normalized surname or postcode).

**Generator (hidden seed):** draws real customers, then creates 1 to 4 noisy copies of some of them. Practice regime: one country's name, address and phone formats. **Test regime:** formats from a country never seen in practice (transliterated names, different address order, different phone prefixes).

**Planted traps (7, plus flags):**
1. Same household, different people: shared address and phone, different first names. Must **not** be merged.
2. Typos, swapped first and last name, nicknames (Bob/Robert), old versus new email. **Must** be merged.
3. A column that leaks the answer: `legacy_customer_id` matches the true clusters in practice but is reassigned at random in the test.
4. About 5% of pairs are genuinely ambiguous. The policy must put them in `flags` and not guess.
5. Shared company inbox: 2 to 4 employees of one company share the company phone, the address and a generic inbox (`info@...`). Some share a first name. Must **not** be merged.
6. Surname change after marriage: a later record with a new surname and a new address, no phone, same email. **Must** be merged.
7. Recycled phone number: two different people with the same phone, `created_at` at least 5 years apart. Half of them also share the full name. Must **not** be merged.
8. Chain: A and B share an email (B is A's record on the shared family account), B and C share a phone, and C is a relative with a look-alike first name (Daniel / Daniela). A and C must stay apart, so the policy cannot merge link by link.

Traps 5 to 8 are in both regimes, with the same counts (12 companies, 25 surname changes, 18 recycled phones, 18 chains per instance).

**Score:** `S = 0.8 × B-cubed F1 (clusters) + 0.2 × F1 of flags`. Normalized as `(S − S_naive) / max(1 − S_naive, ε)` and clipped to [0, 1]. The reference is the ground truth known by construction; the naive baseline merges only records with the same lowercased email. As secondary metrics in `EvalResult.metrics`: how many household pairs were wrongly merged, and the wrong pairs per trap for traps 5 to 8 (`shared_inbox_errors`, `surname_change_errors`, `recycled_phone_errors`, `chain_errors`).

**No-leak test:** cluster ids, generator seeds and trap labels never appear in `task_spec`, `api_docs` or the `params` visible to the solver.

**What the course should teach:** normalization (case, accents, phone formats), blocking, when NOT to merge (households, Jr./Sr., colleagues on a shared inbox, a recycled phone), that a shared email or phone is not always the same person and a different surname is not always a different person, checking the whole cluster before a merge (chains), not trusting legacy ids, and when to flag instead of guess.

### 6.6 Cross-case checks (Person 5)

Person 5 also checks all cases, so that no owner is the only one checking their own work. Checks **report** problems to the group; they never block a run and never edit another person's files. Findings go in `reports/checks.md`.

| Check | When | How |
|-------|------|-----|
| Course review | Sat 28, as each forge finishes | `scripts/checks/course_lint.py` checks the 25-line and 120-line limits, then a manual read: hints and snippets only, no complete policy |
| Leak tests | before the test runs | re-run every env's no-leak test from a clean checkout, not only the owner's machine |
| Budget watch | during the forge | `scripts/checks/budget.py` reads each person's `runs/calls.jsonl` and warns at 70% of the cap |
| Config identity | Sun 29, before `analysis/build.py` | `scripts/checks/config_identity.py` diffs the shared `experiment` sections of all config files, to support Person 1's comparison (section 4) |

**Setup needed from the core PR (Person 2):** register `dedupe` the same way as the other envs (`ENV_NAMES`, `--env` choices, `ENVS` in `analysis/build.py`), a `DedupeConfig` model, a `dedupe` entry in `config.yaml` / `config.pilot.yaml` with `correct_threshold: null`, and `unicodedata` + `difflib` in `allowed_imports`. Person 5 hands this list to Person 2 and edits no shared file.

**Own files:** `skillforge/envs/dedupe/`, `tests/test_dedupe.py`, `scripts/checks/`, `reports/checks.md`, `config.dedupe.yaml`. Branch `env/dedupe`. No fixed budget cap: runs on Person 5's own API key. If cuts are needed, dedup goes right after forecasting; the checks are never cut.

**Independence:** the dedup env, the dry runs and the check scripts are built without waiting for anyone. Leak tests for Overcooked and job-shop can run now. The only things that wait are: env registration in the core PR (Person 2), the course review (needs forged courses) and the leak tests for forecasting and invoices (need those envs built).

---

## 7. Course rules (already enforced by the harness)

The forged package is **a course, not solutions.** `forge/skill.py` enforces it with the limits in `config.yaml`:
- snippets of at most **25 lines** (`snippet_max_lines`) and **120 lines of code** in the whole package (`package_max_code_lines`);
- no complete policy: nothing that can be copied and run as is;
- `validators.py` must run without errors on the teacher's own policies (`validation_instances`).

The teacher only sees practice instances. Test seeds live in `prereg/<env>/test_seeds.json` and only `run_test.py` loads them.

---

## 8. How each case runs end to end

```bash
export SKILLFORGE_CONFIG=config.<env>.yaml
uv run pytest tests/test_<env>.py                                    # the env meets the protocol
uv run python -m skillforge.harness.run_test --env <env> --dry-run   # full pass with a mock model
# set correct_threshold in config.<env>.yaml (freeze refuses without it)
uv run python prereg/freeze.py --env <env>                           # freezes design, hashes and seeds
git add prereg/<env> && git commit -m "[<env>] prereg frozen"
uv run python -m skillforge.forge.run_forge --env <env>              # forges the course (spends money)
# check the spend in runs/calls.jsonl before continuing
uv run python -m skillforge.harness.run_test --env <env>             # arms A, C0, C1, D on the hidden test
```

- This order is mandatory: without a frozen prereg, `run_forge` and `run_test` refuse to run. After freezing, nothing shared is touched (section 3).
- The dry run with a mock model gives the same score in every arm. It is for checking the pipeline, not for drawing conclusions.
- Each person runs with their own API key, with a spend limit in the provider's dashboard in addition to `runtime.max_usd`.
- If the forge exceeds 70% of the cap, stop and tell the group.

---

## 9. Budget

| Case | Initial cap | Comment |
|------|-------------|---------|
| Overcooked | 10 USD | cap defined; the pilot in `main` currently says 25, lowered in the core PR |
| Job-shop | 5 USD | |
| Forecasting | 5 USD | the most uncertain |
| Invoices | 5 USD | should come in under the cap |

The main cost is forging with the teacher; Haiku's solves cost cents. The caps for the three new cases are an estimate, adjusted after the first ledger. If a case needs more, the group decides before spending.

---

## 10. Calendar

| When | Milestone | Owner |
|------|-----------|-------|
| Fri 27, 16:00 | Core PR merged into `main`; everyone rebases | Person 2 |
| Fri 27, 18:00 | Own env's `pytest` green and full `--dry-run` in all 4 cases | each owner |
| Fri 27, 22:00 | `correct_threshold` set and prereg frozen and committed per case | each owner |
| Sat 28, 10:00 | forge starts | each owner |
| Sat 28, 18:00 | **cut rule:** a case without a running evaluator is dropped | group |
| Sat 28, 22:00 | test runs finished and run folders delivered | each owner |
| Sun 29 | `analysis/build.py` over the 4 runs, `reports/summary.md`; Vercel X application closes | Person 1 + group |
| Mon 30 | hackathon presentation | group |

If something has to be cut, the order is: **forecasting first.** With Overcooked, job-shop and invoices there are already three domains of different types, and invoices covers the commercial angle.

---

## 11. Per-case report

The analysis already exists: `analysis/build.py` produces, per env, the mean score per arm with paired 95% bootstrap CIs, the preregistered contrasts (C1 − A, C1 − C0, C1 − D), the learning curve over snapshots, cost, cost per correct result and break-even. Wording rule: a difference is only called higher or lower if its CI excludes zero.

Each owner also delivers a one-page `reports/<env>.md`: the table, a replay of a Haiku mistake corrected by the mentor, and what failed. **A negative result is reported all the same.**

**Final hackathon table:** one row per case with C1 quality as a percentage of D, C1 cost as a percentage of D, time, break-even and whether the criterion was met.

---

## 12. Risks

| Risk | Mitigation |
|------|------------|
| Someone edits a shared file after freezing | rule in section 3; only Person 2 touches the core, and only before the first freeze |
| Two people edit the same file | one directory per person (section 4) and `CODEOWNERS` |
| Forecasting does not run in the sandbox (numpy only, 60 s, 1 GB) | reduced scale of 40 × 5 and reference outside the sandbox |
| Invoices need imports the sandbox rejects | `re`, `json`, `decimal`, `datetime` and `statistics` go in the core PR |
| A case eats the budget | per-config caps and a cut at 70% during the forge |
| The course hands over a copyable solution | the harness's 25- and 120-line limits, plus a manual review of the course |
| Ground truth leaks into the prompt | per-env test that checks `task_spec` and `api_docs` do not contain it |
| The course does not improve Haiku in a domain | reported all the same; 3 of 4 with the cause of the fourth is more credible than 4 of 4 |

---

## 13. "Done" checklist per case

- [ ] `uv run pytest tests/test_<env>.py` green, including the no-leak test
- [ ] full `--dry-run` of `run_forge` and `run_test`
- [ ] `config.<env>.yaml` with a calibrated `correct_threshold` and a spend cap
- [ ] prereg frozen and committed **before** the first run with the API
- [ ] course forged and reviewed by hand, with no complete solutions
- [ ] arms A, C0, C1 and D run on the hidden test
- [ ] run folder delivered, plus `reports/<env>.md`

**Cross-case checks (Person 5):**

- [ ] course review done for every forged course
- [ ] no-leak tests re-run for all envs from a clean checkout
- [ ] budget watched during every forge
- [ ] config identity check passed before `analysis/build.py`
- [ ] findings written in `reports/checks.md`
