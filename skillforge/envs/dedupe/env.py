"""Customer dedup environment: implements the Environment protocol (plan section 6.5).

The policy runs once in the sandbox on the whole export, with the record order shuffled by the
evaluation seed. Only the records enter the sandbox; the truth stays in the parent, which
validates the output and scores it (reference.py). Crash, timeout, a missing or unknown record
id, or a malformed flag => invalid, score 0. `evaluate` never raises.
"""

from __future__ import annotations

import inspect
import random
from types import SimpleNamespace
from typing import Any

from skillforge.config import Config
from skillforge.envs.base import EvalResult, Instance
from skillforge.envs.dedupe import api, generator, reference
from skillforge.sandbox import SandboxLimits, check_policy_code, run_policy

DRIVER = "skillforge.envs.dedupe.driver:run_resolve"
VALIDATOR_DRIVER = "skillforge.envs.dedupe.driver:run_validators"
API_MODULE = "skillforge.envs.dedupe.api"
VALIDATOR_TIMEOUT_S = 20
MAX_FLAGS = 5000
SOLVER_FIELDS = tuple(api.Record.__dataclass_fields__)
# ponytail: used until the core PR adds DedupeConfig (reports/core_pr_request.md).
DEFAULTS = SimpleNamespace(n_practice=10, n_test=10, correct_threshold=None)


class DedupeEnv:
    name = "dedupe"
    api_module = API_MODULE

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ec = getattr(cfg.experiment.envs, "dedupe", None) or DEFAULTS
        self._practice: list[Instance] | None = None

    # ------------------------------------------------------------------ instances

    def practice_instances(self) -> list[Instance]:
        if self._practice is None:
            # Same seeds as skillforge.prereg.practice_seeds, which needs the config entry.
            seeds = [self.cfg.experiment.practice_seed_base + i for i in range(self.ec.n_practice)]
            self._practice = [self._instance(f"dd-practice-{i:02d}", "practice", generator.generate(s, "practice"))
                              for i, s in enumerate(seeds)]
        return list(self._practice)

    def test_instances(self, test_seeds: list[int]) -> list[Instance]:
        return [self._instance(f"dd-test-{i:02d}", "test", generator.generate(s, "test"))
                for i, s in enumerate(test_seeds)]

    def _instance(self, iid: str, split: str, params: dict[str, Any]) -> Instance:
        return Instance(env=self.name, instance_id=iid, split=split, params=params)

    @staticmethod
    def solver_records(params: dict[str, Any]) -> list[dict[str, str]]:
        """The only part of an instance the policy ever sees."""
        return [{k: r[k] for k in SOLVER_FIELDS} for r in params["records"]]

    # ------------------------------------------------------------------ text for solvers

    def task_spec(self, inst: Instance) -> str:
        recs = self.solver_records(inst.params)
        sample = random.Random(inst.instance_id).sample(recs, 8)
        rows = ["| " + " | ".join(SOLVER_FIELDS) + " |", "|" + "---|" * len(SOLVER_FIELDS)]
        rows += ["| " + " | ".join(r[k] for k in SOLVER_FIELDS) + " |" for r in sample]
        sources = sorted({r["source_system"] for r in recs})
        return (
            "# Task: customer deduplication\n\n"
            f"Write a Python `Policy` that receives a CRM export of {len(recs)} customer records and "
            "decides which records belong to the same real-world customer. Records were merged from "
            f"several source systems ({', '.join(sources)}) of varying quality.\n\n"
            "## Sample records\n" + "\n".join(rows) + "\n\n"
            "Return a cluster label for every record id, and flag the pairs where the evidence is not "
            "enough to decide. Your policy is also evaluated on other exports it has not seen, which "
            "may come from other countries and formats, so do not hard-code record ids or values."
        )

    def api_docs(self) -> str:
        return api.API_DOCS.replace("{allowed}", ", ".join(self.cfg.experiment.sandbox.allowed_imports))

    def dry_run_policy_code(self) -> str:
        from skillforge.envs.dedupe import reference_policy

        return inspect.getsource(reference_policy)

    # ------------------------------------------------------------------ evaluation

    def evaluate(self, policy_code: str, inst: Instance, seed: int, record: bool = True) -> EvalResult:
        return self._run(policy_code, inst, generator.derive_seed("eval", seed))

    def dev_evaluate(self, policy_code: str, inst: Instance) -> EvalResult:
        return self._run(policy_code, inst, generator.derive_seed("dev", inst.instance_id))

    def limits(self) -> SandboxLimits:
        sb = self.cfg.experiment.sandbox
        return SandboxLimits(timeout_s=sb.timeout_s, memory_mb=sb.memory_mb,
                             allowed_imports=list(sb.allowed_imports), extra_allowed_modules=[API_MODULE])

    def _run(self, code: str, inst: Instance, order_seed: int) -> EvalResult:
        try:
            return self._score(code, inst, order_seed)
        except Exception as e:  # noqa: BLE001 - evaluate never raises
            return EvalResult.invalid(f"evaluation failed: {e!r}", "bad_output")

    def _score(self, code: str, inst: Instance, order_seed: int) -> EvalResult:
        params = inst.params
        recs = self.solver_records(params)
        random.Random(order_seed).shuffle(recs)
        r = run_policy(code, DRIVER, {"records": recs}, self.limits())
        diag = {"elapsed_s": r.elapsed_s, "peak_rss_mb": r.peak_rss_mb}
        if not r.ok:
            return EvalResult.invalid(r.error or "sandbox failure", r.error_kind, **diag)
        res = r.result or {}
        if res.get("invalid"):
            return EvalResult.invalid(res["invalid"], "bad_output", **diag)
        clusters, flags = res.get("clusters"), res.get("flags")
        ids = set(params["truth"])
        if not isinstance(clusters, dict) or set(clusters) != ids:
            missing = len(ids - set(clusters or {}))
            return EvalResult.invalid(f"clusters must map every record id exactly once ({missing} missing)",
                                      "bad_output", **diag)
        if not isinstance(flags, list) or len(flags) > MAX_FLAGS or \
                any(len(f) != 2 or f[0] == f[1] or not set(f) <= ids for f in flags):
            return EvalResult.invalid(f"flags must be at most {MAX_FLAGS} pairs of two different record ids",
                                      "bad_output", **diag)
        m = reference.combined(clusters, flags, params)
        s_naive = reference.naive_S(params)
        return EvalResult(
            score=reference.score(m["S"], s_naive), valid=True,
            metrics={**m, "S_naive": s_naive, "household_merges": reference.household_merges(clusters, params),
                     **{f"{k}_errors": v for k, v in reference.trap_errors(clusters, params).items()},
                     "n_clusters": len(set(clusters.values())), "n_flags": len(flags), **diag},
        )

    def run_validators(self, policy_code: str, inst: Instance, validators_code: str) -> list[str]:
        lim = self.limits()
        chk = check_policy_code(validators_code, lim.allowed_imports, lim.extra_allowed_modules, required_class=None)
        if not chk.ok:
            return ["validators: rejected: " + "; ".join(chk.errors)]
        lim.timeout_s = VALIDATOR_TIMEOUT_S
        r = run_policy(policy_code, VALIDATOR_DRIVER,
                       {"validators": validators_code, "records": self.solver_records(inst.params),
                        "allowed_imports": lim.allowed_imports, "extra_allowed_modules": lim.extra_allowed_modules},
                       lim)
        if not r.ok:
            return [f"validators: policy could not be loaded ({r.error_kind}): {(r.error or '')[-500:]}"]
        if "error" in r.result:
            return ["validators: check() failed: " + r.result["error"][-800:]]
        return r.result["messages"]
