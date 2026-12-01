# Core PR request from Person 5 (dedupe)

Shared, hashed files that `dedupe` needs changed (plan sections 3 and 6.6). Person 5 edits none of them.
Until these land, `config.dedupe.yaml` does not load (`EnvsConfig` is strict) and the harness
`--dry-run` cannot run for `dedupe`. `tests/test_dedupe.py` already passes without them.

1. **Register the env**
   - `skillforge/envs/__init__.py`: add `"dedupe"` to `ENV_NAMES`.
   - `--env` `choices` in `harness/run_test.py`, `harness/run_practice.py` and `forge/run_forge.py`.
   - `ENVS` list in `analysis/build.py`.
2. **`skillforge/config.py`**
   ```python
   class DedupeConfig(_Strict):
       n_practice: int = 10
       n_test: int = 10
       # Score is in [0, 1]. Set before freezing.
       correct_threshold: float | None = None
   ```
   And add `dedupe: DedupeConfig` to `EnvsConfig`.
3. **`config.yaml` and `config.pilot.yaml`**
   - `experiment.envs.dedupe: {n_practice: 10, n_test: 10, correct_threshold: null}`
   - `experiment.forge.round_instances.dedupe: [0, 1, 2, 3]`
   - `experiment.forge.validation_instances.dedupe: [0, 1, 2]`
4. **`experiment.sandbox.allowed_imports`**: add `unicodedata` and `difflib` (accent folding and
   fuzzy string matching). `re` comes with the invoices request. The env renders this list in
   `api_docs()`, so the docs stay in sync without further changes.
5. **Optional, Person 2's file**: `tests/test_jobshop.py::test_shared_code_never_imports_an_env`
   should also reject `skillforge.envs.dedupe` imports from shared code.

Once this lands, `config.dedupe.yaml` gets the matching `forge` entries (point 3) and the
`dedupe` env falls back to nothing: `DedupeEnv` reads `cfg.experiment.envs.dedupe` directly.
