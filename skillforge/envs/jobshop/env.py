"""Stochastic job-shop environment: implements the Environment protocol.

Scoring: the policy runs in the sandbox on every scenario (realized processing times and
breakdowns drawn from the scenario seed) and its decisions are recorded. The parent REPLAYS
the decisions in a clean simulator; the replayed weighted tardiness is what counts. With WT summed
over the scenarios: score = 1 - (WT_policy - WT_ref) / max(WT_EDD - WT_ref, 1), clipped to
[0, 1] (see reference.py for WT_ref). Summing first (a ratio of sums) keeps one scenario with a
tiny EDD-to-reference gap from dominating the score; per-scenario scores are still reported. Crash, timeout, invalid decision
or an idle-forever deadlock => invalid, score 0.
"""

from __future__ import annotations

import inspect
from typing import Any

from skillforge.config import Config
from skillforge.envs.base import EvalResult, Instance
from skillforge.envs.jobshop import api, generator, reference, sim
from skillforge.prereg import practice_seeds
from skillforge.sandbox import SandboxLimits, check_policy_code, run_policy

DRIVER = "skillforge.envs.jobshop.driver:run_scenarios"
VALIDATOR_DRIVER = "skillforge.envs.jobshop.driver:run_validators"
API_MODULE = "skillforge.envs.jobshop.api"
SCENARIOS = 3            # scenarios per evaluation (like Overcooked's 3 episode seeds)
VALIDATOR_TIMEOUT_S = 20


class JobshopEnv:
    name = "jobshop"
    api_module = API_MODULE

    def __init__(self, cfg: Config, reference_cache_dir=None):
        self.cfg = cfg
        self.ec = cfg.experiment.envs.jobshop
        # Hindsight references are cached under the configured runs dir (tests get their own).
        self.ref_cache = reference_cache_dir or (cfg.runs_dir / "cache" / "jobshop_ref")
        self._practice: list[Instance] | None = None

    # ------------------------------------------------------------------ instances

    def practice_instances(self) -> list[Instance]:
        if self._practice is None:
            self._practice = [self._instance(f"js-practice-{i:02d}", "practice", generator.generate(s, "practice"))
                              for i, s in enumerate(practice_seeds(self.cfg, self.name))]
        return list(self._practice)

    def test_instances(self, test_seeds: list[int]) -> list[Instance]:
        # Test instances come from the shifted "test" regime. Params never contain the seed.
        return [self._instance(f"js-test-{i:02d}", "test", generator.generate(s, "test"))
                for i, s in enumerate(test_seeds)]

    def _instance(self, iid: str, split: str, params: dict[str, Any]) -> Instance:
        return Instance(env=self.name, instance_id=iid, split=split, params=params)

    # ------------------------------------------------------------------ text for solvers

    def task_spec(self, inst: Instance) -> str:
        p = inst.params
        rows = ["| job | release | due | weight | family | operations (machine:nominal time) |",
                "|---|---|---|---|---|---|"]
        for j in p["jobs"]:
            ops = " → ".join(f"M{m}:{t}" for m, t in j["ops"])
            rows.append(f"| {j['id']} | {j['release']} | {j['due']} | {j['weight']} | {j['family']} | {ops} |")
        setups = []
        for m, mat in enumerate(p["setup"]):
            setups.append(f"Machine {m} (row = previous family, column = next family):")
            setups += ["  " + " ".join(f"{x:>2}" for x in r) for r in mat]
        return (
            "# Task: stochastic job-shop dispatching\n\n"
            f"Write a Python `Policy` that dispatches jobs on {p['n_machines']} machines to minimize total "
            f"weighted tardiness. It is scored on {SCENARIOS} random scenarios of this instance.\n\n"
            "## Jobs\n" + "\n".join(rows) + "\n\n"
            "## Setup times\n```\n" + "\n".join(setups) + "\n```\n\n"
            "## Uncertainty\nRealized processing times vary randomly around the nominal times, and machines "
            "break down at random moments (the running operation pauses until the repair). How noisy "
            "and how failure-prone the shop is varies between instances and is not given.\n\n"
            "Your policy is also evaluated on other instances it has not seen, so do not hard-code job "
            "ids or times; read them from the `Problem` and `SimState`."
        )

    def api_docs(self) -> str:
        return api.API_DOCS

    def dry_run_policy_code(self) -> str:
        from skillforge.envs.jobshop import reference_policy

        return inspect.getsource(reference_policy)

    # ------------------------------------------------------------------ evaluation

    def evaluate(self, policy_code: str, inst: Instance, seed: int, record: bool = True) -> EvalResult:
        seeds = [generator.derive_seed("eval", seed, k) for k in range(SCENARIOS)]
        return self._run(policy_code, inst, seeds, record=record)

    def dev_evaluate(self, policy_code: str, inst: Instance) -> EvalResult:
        seeds = [generator.derive_seed("dev", inst.instance_id, k) for k in range(SCENARIOS)]
        return self._run(policy_code, inst, seeds, record=False)

    def limits(self) -> SandboxLimits:
        sb = self.cfg.experiment.sandbox
        return SandboxLimits(timeout_s=sb.timeout_s, memory_mb=sb.memory_mb,
                             allowed_imports=list(sb.allowed_imports), extra_allowed_modules=[API_MODULE])

    def reference(self, params: dict[str, Any], scen_seed: int) -> dict[str, Any]:
        return reference.reference(params, scen_seed, self.ec.cpsat_time_limit_s, self.ref_cache)

    def _run(self, code: str, inst: Instance, seeds: list[int], record: bool) -> EvalResult:
        params = inst.params
        r = run_policy(code, DRIVER, {"params": params, "seeds": seeds}, self.limits())
        diag = {"elapsed_s": r.elapsed_s, "peak_rss_mb": r.peak_rss_mb}
        if not r.ok:
            return EvalResult.invalid(r.error or "sandbox failure", r.error_kind, **diag)
        res = r.result or {}
        if res.get("invalid"):
            return EvalResult.invalid(res["invalid"], "invalid_action", **diag)
        scens = res.get("scenarios")
        if not isinstance(scens, list) or len(scens) != len(seeds):
            return EvalResult.invalid("malformed driver output", "bad_output", **diag)

        wts, scores, refs, child_wts, traj = [], [], [], [], None
        for k, (sc, seed) in enumerate(zip(scens, seeds)):
            dec = sc.get("decisions") if isinstance(sc, dict) else None
            if not isinstance(dec, list) or any(not isinstance(d, list) or len(d) != 3 for d in dec):
                return EvalResult.invalid("malformed decision log", "bad_output", **diag)
            scen = generator.realize(params, seed)
            try:
                rep = sim.replay(params, scen, dec)
            except sim.InvalidDecision as e:
                return EvalResult.invalid(f"replay rejected the decision log: {e}", "bad_output", **diag)
            ref = self.reference(params, seed)
            wts.append(rep.weighted_tardiness)
            child_wts.append(sc.get("weighted_tardiness"))
            refs.append({"wt_edd": ref["wt_edd"], "wt_ref": ref["wt_ref"], "ref_source": ref["ref_source"]})
            scores.append(reference.score(rep.weighted_tardiness, ref))
            if record and k == 0:
                traj = self._trajectory(inst, scen, rep, ref)
        total = reference.score(sum(wts), {"wt_edd": sum(r["wt_edd"] for r in refs),
                                           "wt_ref": sum(r["wt_ref"] for r in refs)})
        return EvalResult(
            score=total, valid=True, trajectory=traj,
            metrics={"weighted_tardiness": wts, "scenario_scores": scores, "references": refs,
                     "replay_mismatch": wts != child_wts, **diag},
        )

    def _trajectory(self, inst: Instance, scen, rep: sim.SimResult, ref) -> dict[str, Any]:
        """Gantt data for the web app: realized schedule, breakdowns, due dates."""
        p = inst.params
        return {
            "env": self.name, "instance_id": inst.instance_id, "n_machines": p["n_machines"],
            "jobs": [{k: j[k] for k in ("id", "release", "due", "weight", "family")} for j in p["jobs"]],
            "schedule": rep.schedule, "completions": rep.completions,
            "breakdowns": [[list(w) for w in d if w[0] <= max(rep.completions)] for d in scen["downs"]],
            "weighted_tardiness": rep.weighted_tardiness, "wt_edd": ref["wt_edd"], "wt_ref": ref["wt_ref"],
        }

    def run_validators(self, policy_code: str, inst: Instance, validators_code: str) -> list[str]:
        lim = self.limits()
        chk = check_policy_code(validators_code, lim.allowed_imports, lim.extra_allowed_modules, required_class=None)
        if not chk.ok:
            return ["validators: rejected: " + "; ".join(chk.errors)]
        lim.timeout_s = VALIDATOR_TIMEOUT_S
        r = run_policy(policy_code, VALIDATOR_DRIVER,
                       {"validators": validators_code, "params": inst.params,
                        "allowed_imports": lim.allowed_imports, "extra_allowed_modules": lim.extra_allowed_modules},
                       lim)
        if not r.ok:
            return [f"validators: policy could not be loaded ({r.error_kind}): {(r.error or '')[-500:]}"]
        if "error" in r.result:
            return ["validators: check() failed: " + r.result["error"][-800:]]
        return r.result["messages"]
