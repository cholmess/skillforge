"""Overcooked environment: implements the Environment protocol.

Scoring: the policy runs in the sandbox for every episode seed and its actions are recorded.
The parent then REPLAYS those actions in a clean simulator (same partner, same seed); the
replayed soup count is the score. Score = mean soups delivered per episode over the episode
seeds. Any crash, timeout, memory kill, rejected import or illegal action => invalid, score 0.
"""

from __future__ import annotations

import threading
from statistics import mean
from typing import Any

from skillforge.config import Config
from skillforge.envs.base import EvalResult, Instance
from skillforge.envs.overcooked import api, layouts, sim
from skillforge.prereg import practice_seeds
from skillforge.sandbox import SandboxLimits, check_policy_code, run_policy

DRIVER = "skillforge.envs.overcooked.driver:run_episodes"
VALIDATOR_DRIVER = "skillforge.envs.overcooked.driver:run_validators"
VALIDATOR_TIMEOUT_S = 20
API_MODULE = "skillforge.envs.overcooked.api"

PARTNER_DESCRIPTION = """\
Your partner (player 2) is a fixed scripted agent, identical in every run. It is overcooked-ai's
GreedyHumanModel: it fetches onions, fills a pot, starts cooking when the pot holds 3 onions,
fetches a dish once a soup is cooking, plates the soup and serves it. It never starts cooking a
pot holding fewer than 3 onions. It never puts items down on counters for you. When a counter
wall separates the two of you, it will pick up onions and dishes that you place on the counters
it can reach. It does not deliberately step aside for you."""


# The partner swaps numpy's *global* RNG state around each action (sim.Partner), so in-process
# simulation is not thread-safe. The harness evaluates in worker threads; replays serialize here.
# (The sandboxed policy runs are separate processes and still run in parallel.)
_REPLAY_LOCK = threading.Lock()


class OvercookedEnv:
    name = "overcooked"
    api_module = API_MODULE  # documented in B_docs
    policy_methods = ("action",)  # what the driver calls on Policy; a skill package may not define it

    def __init__(self, cfg: Config, planner_dir: str | None = None):
        self.cfg = cfg
        self.ec = cfg.experiment.envs.overcooked
        self._practice: list[Instance] | None = None
        sim.set_planner_cache_dir(planner_dir or sim.default_planner_dir())

    # ------------------------------------------------------------------ instances

    def practice_instances(self) -> list[Instance]:
        # Generation validates every layout by simulation (seconds each); the forge asks often.
        if self._practice is None:
            self._practice = self._build_practice()
        return list(self._practice)

    def _build_practice(self) -> list[Instance]:
        out = []
        for i, seed in enumerate(practice_seeds(self.cfg, self.name)):
            fam = layouts.PRACTICE_FAMILIES[i % len(layouts.PRACTICE_FAMILIES)]
            grid, feats = layouts.generate(fam, seed, self.ec.horizon)
            out.append(self._instance(f"oc-practice-{i:02d}-{fam}", "practice", grid, feats))
        for name in layouts.PACKAGE_LAYOUTS:
            grid, feats = layouts.package_layout(name, self.ec.horizon)
            out.append(self._instance(f"oc-practice-pkg-{name}", "practice", grid, feats))
        return out

    def test_instances(self, test_seeds: list[int]) -> list[Instance]:
        out = []
        for i, seed in enumerate(test_seeds):
            fam = layouts.TEST_FAMILIES[i % len(layouts.TEST_FAMILIES)]
            grid, feats = layouts.generate(fam, seed, self.ec.horizon)
            feats.pop("gen_seed", None)  # never write hidden seeds into instance params / logs
            out.append(self._instance(f"oc-test-{i:02d}-{fam}", "test", grid, feats))
        return out

    def _instance(self, iid: str, split: str, grid, feats: dict[str, Any]) -> Instance:
        return Instance(env=self.name, instance_id=iid, split=split,
                        params={"grid": list(grid), "features": feats})

    # ------------------------------------------------------------------ text for solvers

    def task_spec(self, inst: Instance) -> str:
        grid = "\n".join(inst.params["grid"])
        return (
            "# Task: Overcooked, cooperative cooking\n\n"
            "Write a Python `Policy` that controls player 1 (agent_index 0) for "
            f"{self.ec.horizon} steps per episode. Your score is the mean number of 3-onion soups "
            f"delivered (by either player) per episode, over {self.ec.episode_seeds} episodes.\n\n"
            "## Map (player 1 = you, player 2 = partner)\n"
            "```\n" + grid + "\n```\n"
            "Legend: ' ' floor, X counter, O onion dispenser, D dish dispenser, P pot, S serving window.\n\n"
            "## Partner\n" + PARTNER_DESCRIPTION + "\n\n"
            "Your policy is also evaluated on other maps it has not seen, so do not hard-code "
            "coordinates; read them from the `Layout`."
        )

    def api_docs(self) -> str:
        return api.API_DOCS

    def dry_run_policy_code(self) -> str:
        """Code the mock model submits in --dry-run (the hand-written reference policy)."""
        return layouts.reference_policy_code()

    # ------------------------------------------------------------------ evaluation

    def evaluate(self, policy_code: str, inst: Instance, seed: int, record: bool = True) -> EvalResult:
        seeds = [layouts.derive_seed("eval", seed, k) for k in range(self.ec.episode_seeds)]
        return self._run(policy_code, inst, seeds, record=record)

    def dev_evaluate(self, policy_code: str, inst: Instance) -> EvalResult:
        # "dev" salt: never equal to an evaluation episode seed derivation.
        seeds = [layouts.derive_seed("dev", inst.instance_id, k) for k in range(self.ec.episode_seeds)]
        return self._run(policy_code, inst, seeds, record=False)

    def run_validators(self, policy_code: str, inst: Instance, validators_code: str) -> list[str]:
        """Messages from a skill's validators.py on this policy (for run_dev feedback).

        Never affects the score. Problems with the validators themselves come back as one
        message starting with "validators:".
        """
        lim = self.limits()
        chk = check_policy_code(validators_code, lim.allowed_imports, lim.extra_allowed_modules, required_class=None)
        if not chk.ok:
            return ["validators: rejected: " + "; ".join(chk.errors)]
        lim.timeout_s = VALIDATOR_TIMEOUT_S
        r = run_policy(policy_code, VALIDATOR_DRIVER,
                       {"validators": validators_code, "grid": list(inst.params["grid"]),
                        "allowed_imports": lim.allowed_imports, "extra_allowed_modules": lim.extra_allowed_modules},
                       lim)
        if not r.ok:
            return [f"validators: policy could not be loaded ({r.error_kind}): {(r.error or '')[-500:]}"]
        if "error" in r.result:
            return ["validators: check() failed: " + r.result["error"][-800:]]
        return r.result["messages"]

    def limits(self) -> SandboxLimits:
        sb = self.cfg.experiment.sandbox
        return SandboxLimits(
            timeout_s=sb.timeout_s,
            memory_mb=sb.memory_mb,
            allowed_imports=list(sb.allowed_imports),
            extra_allowed_modules=[API_MODULE],
        )

    def _run(self, code: str, inst: Instance, seeds: list[int], record: bool) -> EvalResult:
        grid = tuple(inst.params["grid"])
        H = self.ec.horizon
        r = run_policy(code, DRIVER, {"grid": list(grid), "horizon": H, "seeds": seeds}, self.limits())
        diag = {"elapsed_s": r.elapsed_s, "peak_rss_mb": r.peak_rss_mb}
        if not r.ok:
            return EvalResult.invalid(r.error or "sandbox failure", r.error_kind, **diag)
        res = r.result or {}
        if res.get("invalid"):
            return EvalResult.invalid(res["invalid"], "invalid_action", **diag)

        episodes = res.get("episodes")
        if not isinstance(episodes, list) or len(episodes) != len(seeds):
            return EvalResult.invalid("malformed driver output", "bad_output", **diag)

        soups, child_soups, trajectory = [], [], None
        for k, (ep, seed) in enumerate(zip(episodes, seeds)):
            acts = ep.get("actions") if isinstance(ep, dict) else None
            if (not isinstance(acts, list) or len(acts) > H
                    or any(not isinstance(a, str) or a not in api.ACTIONS for a in acts)):
                return EvalResult.invalid("malformed action log", "bad_output", **diag)
            want = record and k == 0
            with _REPLAY_LOCK:
                rep = sim.replay(grid, H, seed, acts, record=want)
            soups.append(rep.soups)
            child_soups.append(ep.get("soups"))
            if want:
                trajectory = self._trajectory(inst, grid, seed, rep)

        return EvalResult(
            score=float(mean(soups)),
            valid=True,
            metrics={
                "soups_per_episode": soups,
                "replay_mismatch": soups != child_soups,  # tampering or nondeterminism; replay wins
                **diag,
            },
            trajectory=trajectory,
        )

    def _trajectory(self, inst: Instance, grid, seed: int, rep: sim.EpisodeResult) -> dict[str, Any]:
        layout = sim.make_layout(grid)
        return {
            "env": self.name,
            "instance_id": inst.instance_id,
            "grid": list(layout.grid),
            "width": layout.width,
            "height": layout.height,
            "horizon": self.ec.horizon,
            "soups": rep.soups,
            "frames": rep.trajectory,
        }
