# SkillForge

An experiment harness testing one hypothesis: can a frontier model (Claude Fable 5.2) transfer a complex capability to a cheap model (Claude Haiku 5.5) so that the cheap model solves new problems close to the frontier model's level, at a lower cost per correct result?

Rigor first: hidden test seeds, ablation arms, preregistration and honest cost accounting.

- Environments: Overcooked-AI (procedurally generated coordination layouts) and stochastic job-shop scheduling.
- Arms: Haiku cold (A), Haiku + generic docs (B_docs), Haiku + fixed skill (C0), Haiku + mentored skill (C1), Fable cold (D).

See [SPEC.md](SPEC.md) for the full design and build phases.

**Status:** Phase 1 (core) done — config, LLM wrapper with cost log and spend guard, sandbox, Environment protocol, preregistration. Reports: [Phase 0](docs/phase0-report.md), [Phase 1](docs/phase1-report.md).

```bash
uv sync                                              # install (Python 3.11)
uv run pytest                                        # tests
uv run python prereg/freeze.py --env overcooked --verify
```
