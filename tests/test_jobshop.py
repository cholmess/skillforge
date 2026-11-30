from __future__ import annotations

import asyncio
import ast
import inspect
import threading

import pytest

from skillforge.envs import make_env
from skillforge.envs.jobshop import api, generator as gen, reference as ref, sim
from skillforge.envs.jobshop.rules import RULES
from skillforge.sandbox import detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")
HEAD = "from skillforge.envs.jobshop.api import SimState\nclass Policy:\n    def __init__(self, problem):\n        self.p = problem\n"


@pytest.fixture
def env(cfg):
    cfg.experiment.envs.jobshop.cpsat_time_limit_s = 2
    return make_env("jobshop", cfg)


# ----------------------------------------------------------------- the Phase 5 acceptance tests


@needs_os_sandbox
def test_plugs_into_unchanged_harness_dry_run_all_arms(cfg):
    from skillforge.harness.run_test import run_test

    cfg.experiment.envs.jobshop.cpsat_time_limit_s = 2
    rows, _ = asyncio.run(run_test(cfg, "jobshop", dry_run=True))
    assert {r["label"] for r in rows} == {"A", "B_docs", "C0@v1", "C1@v1", "C1@v3", "C1@v5", "D"}
    assert all(r["valid"] and not r["infra_error"] and 0 <= r["score"] <= 1 for r in rows)


def test_shared_code_never_imports_an_env():
    """Harness, arms, forge, llm and sandbox are env-agnostic: no import of a concrete env."""
    from pathlib import Path

    from skillforge import PACKAGE_ROOT

    for sub in ("harness", "arms", "forge", "llm", "sandbox"):
        for f in (Path(PACKAGE_ROOT) / sub).rglob("*.py"):
            tree = ast.parse(f.read_text())
            mods = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
            mods += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
            assert not [m for m in mods if m.startswith(("skillforge.envs.overcooked", "skillforge.envs.jobshop", "skillforge.envs.dedupe"))], f


@needs_os_sandbox
def test_reference_policy_end_to_end(env):
    inst = env.practice_instances()[0]
    r = env.evaluate(env.dry_run_policy_code(), inst, seed=123)
    assert r.valid and 0 <= r.score <= 1 and r.metrics["replay_mismatch"] is False
    assert len(r.metrics["weighted_tardiness"]) == 3
    t = r.trajectory
    assert t["schedule"] and len(t["completions"]) == len(inst.params["jobs"])
    assert t["weighted_tardiness"] == r.metrics["weighted_tardiness"][0]


@needs_os_sandbox
def test_edd_scores_zero_and_reference_scores_high(env):
    inst = env.practice_instances()[1]
    edd = HEAD + "    def choose(self, st):\n        return min(st.candidates, key=lambda j: (st.jobs[j].due, j))\n"
    r = env.evaluate(edd, inst, seed=7)
    refs = r.metrics["references"]
    assert r.metrics["weighted_tardiness"] == [x["wt_edd"] for x in refs]
    assert r.score == 0.0 or sum(x["wt_edd"] for x in refs) == sum(x["wt_ref"] for x in refs)


@needs_os_sandbox
@pytest.mark.parametrize("body,kind", [
    ("    def choose(self, st):\n        return None\n", "invalid_action"),         # idles forever
    ("    def choose(self, st):\n        return 999\n", "invalid_action"),
    ("    def choose(self, st):\n        return True\n", "invalid_action"),
    ("    def choose(self, st):\n        return 1 / 0\n", "crash"),
])
def test_invalid_policies_score_zero(env, body, kind):
    r = env.dev_evaluate(HEAD + body, env.practice_instances()[0])
    assert not r.valid and r.score == 0.0 and r.error_kind == kind


@needs_os_sandbox
def test_numpy_int_ids_accepted(env):
    code = "import numpy as np\n" + HEAD + "    def choose(self, st):\n        return np.int64(min(st.candidates))\n"
    assert env.dev_evaluate(code, env.practice_instances()[0]).valid


# ----------------------------------------------------------------- simulator


def test_finish_time_pauses_for_breakdowns():
    assert sim.finish_time(0, 10, []) == 10
    assert sim.finish_time(0, 10, [(5, 8)]) == 13          # pause 3
    assert sim.finish_time(0, 10, [(10, 20)]) == 10        # breakdown right at the end: no effect
    assert sim.finish_time(4, 10, [(0, 6), (8, 9)]) == 17  # starts during the tail of a window


def test_replay_reproduces_and_rejects_tampering():
    P = gen.generate(3, "practice")
    S = gen.realize(P, 11)
    live = sim.run(P, S, RULES["ATCS"](sim.problem_from_params(P)).choose)
    assert sim.replay(P, S, live.decisions).weighted_tardiness == live.weighted_tardiness
    bad = [list(d) for d in live.decisions]
    bad[0][0] += 1
    with pytest.raises(sim.InvalidDecision):
        sim.replay(P, S, bad)
    with pytest.raises(sim.InvalidDecision):
        sim.replay(P, S, live.decisions + [[0, 0, 0]])


def test_policy_never_sees_the_future():
    """Running ops have no end time; snapshots expose no realized durations or breakdown windows."""
    P = gen.generate(1, "practice")
    S = gen.realize(P, 5)
    seen = []

    def spy(st: api.SimState):
        for js in st.jobs:
            for o in js.ops:
                if o.start is not None and o.end is None:
                    seen.append(o)
                assert o.end is None or o.end <= st.time
        assert set(vars(st.machines[0])) == {"id", "running_job", "running_since", "down", "last_family"}
        return st.candidates[0]

    sim.run(P, S, spy)
    assert seen  # running ops were observed, always without an end


def test_generation_deterministic_and_regimes_shift():
    assert gen.generate(4, "practice") == gen.generate(4, "practice")
    assert gen.generate(4, "practice") != gen.generate(5, "practice")
    pr, te = gen.REGIMES["practice"], gen.REGIMES["test"]
    assert te["breakdown_rate"] > pr["breakdown_rate"] and te["noise_sigma"] > pr["noise_sigma"]
    assert te["due_factor"][1] < pr["due_factor"][1]


def test_validator_keeps_only_instances_where_rules_differ():
    for seed in range(5):
        P = gen.generate(seed, "practice")
        S = gen.realize(P, gen.derive_seed("jobshop-check", "practice", seed, P["gen_attempt"], 0))
        prob = sim.problem_from_params(P)
        wts = {n: sim.run(P, S, R(prob).choose).weighted_tardiness for n, R in RULES.items()}
        assert wts["EDD"] - min(wts.values()) >= gen.MIN_RULE_GAP


def test_test_instances_hide_seeds_and_use_test_regime(env):
    insts = env.test_instances([987654, 123456])
    assert [i.instance_id for i in insts] == ["js-test-00", "js-test-01"]
    for i in insts:
        assert i.params["regime"] == "test" and "987654" not in str(i.params) and "123456" not in str(i.params)


def test_task_spec_does_not_reveal_regime_parameters(env):
    inst = env.practice_instances()[0]
    spec = env.task_spec(inst)
    for k in ("noise_sigma", "breakdown_rate", str(inst.params["breakdown_rate"])):
        assert k not in spec


# ----------------------------------------------------------------- reference and score


def test_reference_is_achievable_and_not_worse_than_rules(tmp_path):
    P = gen.generate(2, "practice")
    r = ref.reference(P, 99, 2, tmp_path)
    assert r["wt_ref"] <= min(r["rules"].values()) and r["wt_edd"] == r["rules"]["EDD"]
    if "simulated_wt" in r["cpsat"]:
        assert r["wt_ref"] <= r["cpsat"]["simulated_wt"]
    assert ref.reference(P, 99, 2, tmp_path) == r  # cached


def test_reference_deterministic_without_cache(tmp_path):
    P = gen.generate(6, "test")
    a = ref.reference(P, 3, 2, tmp_path / "a")
    b = ref.reference(P, 3, 2, tmp_path / "b")
    assert a == b


def test_reference_concurrent_same_key_solves_once(tmp_path, monkeypatch):
    calls = []
    real = ref._compute

    def counting(*a):
        calls.append(1)
        return real(*a)

    monkeypatch.setattr(ref, "_compute", counting)
    P = gen.generate(0, "practice")
    out, errs = [], []

    def go():
        try:
            out.append(ref.reference(P, 1, 1, tmp_path))
        except Exception as e:  # pragma: no cover - the bug this test guards against
            errs.append(e)

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and len(calls) == 1 and all(o == out[0] for o in out)
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("wt,expected", [(100, 0.0), (20, 1.0), (60, 0.5), (500, 0.0), (0, 1.0)])
def test_score_formula(wt, expected):
    assert ref.score(wt, {"wt_edd": 100, "wt_ref": 20}) == expected


def test_rules_and_reference_policy_use_only_the_public_api():
    from skillforge.envs.jobshop import reference_policy, rules

    for mod in (rules, reference_policy):
        tree = ast.parse(inspect.getsource(mod))
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert mods <= {"__future__", "math", "skillforge.envs.jobshop.api"}


def test_api_module_has_no_heavy_imports():
    tree = ast.parse(inspect.getsource(api))
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
           {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert mods <= {"__future__", "dataclasses", "typing"}


@needs_os_sandbox
def test_validators_run_on_jobshop(env):
    inst = env.practice_instances()[0]
    v = "def check(Policy, problem):\n    Policy(problem)\n    return ['jobs=%d' % len(problem.jobs)]\n"
    assert env.run_validators(env.dry_run_policy_code(), inst, v) == [f"jobs={len(inst.params['jobs'])}"]


@needs_os_sandbox
def test_jobshop_forge_dry_run_then_test_dry_run(cfg):
    """The unchanged forge runs on job-shop (reduced rounds), then the test dry run uses its contexts."""
    from pathlib import Path

    from skillforge.forge.run_forge import run_forge
    from skillforge.harness.run_test import run_test

    cfg.experiment.envs.jobshop.cpsat_time_limit_s = 1
    cfg.experiment.mentor_rounds = 1
    cfg.experiment.skill_snapshots = [1, 2]
    cfg.experiment.forge.round_instances["jobshop"] = [0, 1]
    cfg.experiment.forge.validation_instances["jobshop"] = [1]  # ATCS loses to EDD on 0
    out = asyncio.run(run_forge(cfg, "jobshop", dry_run=True))
    import json

    rec = json.loads(out.read_text())
    assert rec["rounds"][0]["accepted"]
    rows, _ = asyncio.run(run_test(cfg, "jobshop", dry_run=True, contexts_root=Path(rec["contexts_root"])))
    assert {r["label"] for r in rows} == {"A", "B_docs", "C0@v1", "C1@v1", "C1@v2", "D"}
    assert all(r["valid"] for r in rows)
