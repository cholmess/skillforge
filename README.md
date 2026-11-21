# SkillForge

An experiment harness testing one hypothesis: can a frontier model (Claude Fable 5.2) transfer a complex capability to a cheap model (Claude Haiku 5.5) so that the cheap model solves new problems close to the frontier model's level, at a lower cost per correct result?

Rigor first: hidden test seeds, ablation arms, preregistration and honest cost accounting.

- Environments: Overcooked-AI (procedurally generated coordination layouts) and stochastic job-shop scheduling.
- Arms: Haiku cold (A), Haiku + generic docs (B_docs), Haiku + fixed skill (C0), Haiku + mentored skill (C1), Fable cold (D).

See [SPEC.md](SPEC.md) for the full design and build phases.

**Status:** Phase 4 (forge) done. Next: fill in prices and `correct_threshold`, freeze `prereg/` and commit, then run the forge (see [Phase 4 report](docs/phase4-report.md#before-a-real-forge-your-steps-the-order-matters)). Reports: [Phase 0](docs/phase0-report.md), [Phase 1](docs/phase1-report.md), [Phase 2](docs/phase2-report.md), [Phase 3](docs/phase3-report.md), [Phase 4](docs/phase4-report.md).

```bash
uv sync                                              # install (Python 3.11)
uv run pytest                                        # tests
uv run python prereg/freeze.py --env overcooked --verify
uv run python -m skillforge.harness.run_test --env overcooked --dry-run      # all arms, mock model
uv run python -m skillforge.harness.run_practice --env overcooked --dry-run
uv run python -m skillforge.forge.run_forge --env overcooked --dry-run       # teacher + mentor, mock model
```
