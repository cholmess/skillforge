from __future__ import annotations

import json

import numpy as np
import pytest

from skillforge.envs.base import Instance
from skillforge.envs.overcooked import OvercookedEnv, api, layouts, sim
from skillforge.sandbox import detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")
H = 400


@pytest.fixture(scope="module")
def planner_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("planners")
    sim.set_planner_cache_dir(d)
    return str(d)


@pytest.fixture
def env(cfg, planner_dir):
    return OvercookedEnv(cfg, planner_dir=planner_dir)


@pytest.fixture(scope="module")
def split_layout(planner_dir):
    return layouts.generate("split", 1, H)


def make_inst(grid, iid="t") -> Instance:
    return Instance(env="overcooked", instance_id=iid, split="practice", params={"grid": list(grid), "features": {}})


POLICY_HEAD = "from skillforge.envs.overcooked.api import STAY\n\nclass Policy:\n    def __init__(self, layout):\n        pass\n\n"

# ----------------------------------------------------------------- the Phase 2 acceptance test


@needs_os_sandbox
def test_reference_policy_end_to_end_scores_above_zero(env, split_layout):
    grid, feats = split_layout
    assert feats["split"] and feats["family"] == "split"
    assert grid not in layouts.package_grids().values()  # genuinely new layout
    r = env.evaluate(layouts.reference_policy_code(), make_inst(grid), seed=123)
    assert r.valid, r.error
    assert r.score > 0
    assert r.metrics["replay_mismatch"] is False
    assert len(r.metrics["soups_per_episode"]) == 3

    traj = r.trajectory
    json.dumps(traj)  # serialisable for the web app
    assert traj["grid"] and traj["width"] == len(traj["grid"][0]) and traj["height"] == len(traj["grid"])
    assert len(traj["frames"]) == H + 1  # every step plus the final state
    f0 = traj["frames"][0]
    assert set(f0) == {"t", "players", "pots", "counters", "actions", "delivered"}
    assert len(f0["players"]) == 2 and set(f0["players"][0]) == {"pos", "facing", "held"}
    assert traj["frames"][-1]["delivered"] == traj["soups"] == r.metrics["soups_per_episode"][0]


@needs_os_sandbox
def test_dev_and_eval_seeds_differ_but_both_score(env, split_layout):
    inst = make_inst(split_layout[0])
    code = layouts.reference_policy_code()
    assert env.dev_evaluate(code, inst).score > 0
    dev = [layouts.derive_seed("dev", inst.instance_id, k) for k in range(3)]
    ev = [layouts.derive_seed("eval", 123, k) for k in range(3)]
    assert not set(dev) & set(ev)


# ----------------------------------------------------------------- invalid results score 0


@needs_os_sandbox
@pytest.mark.parametrize("body,kind", [
    ("    def action(self, state, i):\n        return 'JUMP'\n", "invalid_action"),
    ("    def action(self, state, i):\n        return (0, -1)\n", "invalid_action"),
    ("    def action(self, state, i):\n        return 1 / 0\n", "crash"),
    ("    def action(self, state, i):\n        while True:\n            pass\n", "timeout"),
])
def test_invalid_policies_score_zero(env, split_layout, body, kind, cfg):
    cfg.experiment.sandbox.timeout_s = 3
    r = env.dev_evaluate(POLICY_HEAD + body, make_inst(split_layout[0]))
    assert not r.valid and r.score == 0.0 and r.error_kind == kind


@needs_os_sandbox
def test_idle_policy_is_valid_with_zero(env, split_layout):
    r = env.dev_evaluate(POLICY_HEAD + "    def action(self, state, i):\n        return STAY\n",
                         make_inst(split_layout[0]))
    assert r.valid and r.score == 0.0  # the partner cannot reach onions on its own


def test_dotted_import_without_alias_rejected(env, split_layout):
    code = "import skillforge.envs.overcooked.api\nclass Policy:\n    pass\n"
    r = env.dev_evaluate(code, make_inst(split_layout[0]))
    assert not r.valid and r.error_kind == "static_check"


# ----------------------------------------------------------------- simulation properties


def _ref_choose(grid):
    from skillforge.envs.overcooked import reference_policy

    pol = reference_policy.Policy(sim.make_layout(grid))
    return lambda v, t: pol.action(v, 0)


def test_replay_reproduces_episode(planner_dir, split_layout):
    grid = split_layout[0]
    live = sim.run_episode(grid, H, 7, _ref_choose(grid))
    rep = sim.replay(grid, H, 7, live.actions)
    assert rep.soups == live.soups > 0 and rep.actions == live.actions


def test_policy_rng_use_cannot_change_partner(planner_dir):
    """The partner has a private RNG: a policy consuming numpy.random must not alter it."""
    grid, _ = layouts.generate("corridor", 2, H)  # corridor => partner gets stuck => uses RNG
    plain = sim.run_episode(grid, H, 11, _ref_choose(grid), record=True)
    base = _ref_choose(grid)

    def noisy(v, t):
        np.random.random(17)
        return base(v, t)

    noisy_run = sim.run_episode(grid, H, 11, noisy, record=True)
    assert [f["actions"][1] for f in plain.trajectory] == [f["actions"][1] for f in noisy_run.trajectory]


def test_partner_never_cooks_incomplete_soup(planner_dir):
    grid, feats = layouts.package_layout("forced_coordination", H)
    assert feats["players_swapped"]  # policy must be on the giving side
    res = sim.run_episode(grid, H, 1, _ref_choose(grid), record=True)
    assert res.soups > 0  # 0 without the guard (Phase 2 finding)
    for f in res.trajectory:
        for p in f["pots"]:
            if p["cooking"] or p["ready"]:
                assert p["onions"] == 3


# ----------------------------------------------------------------- generator and validator


@pytest.mark.parametrize("family", sorted(layouts.FAMILIES))
def test_every_family_generates_valid_layouts(planner_dir, family):
    grid, feats = layouts.generate(family, 5, H)
    ok, why, _ = layouts.structural_check(grid)
    assert ok, why
    assert sum(feats["reference_soups"]) >= 1
    if family.startswith("split"):
        assert feats["split"] and feats["shared_counters"] >= 1


def test_generation_is_deterministic(planner_dir):
    assert layouts.generate("ring", 3, H)[0] == layouts.generate("ring", 3, H)[0]
    assert layouts.generate("ring", 3, H)[0] != layouts.generate("ring", 4, H)[0]


@pytest.mark.parametrize("grid,reason", [
    (("XXPXX", "O 1 X", "  2 D", "XXSXX"), "open border"),
    (("XXXXX", "O 1 X", "X 2 D", "XXSXX"), "need O, D, P, S"),
    (("XXPXX", "O 1 X", "X 3 D", "XXSXX"), "players"),
    # split with the partner on the onion side: the partner would have to give -> unsolvable
    (("XXXXXXX", "O2X1 PX", "X X  SX", "XDXXXXX"), "partner side lacks pot"),
])
def test_validator_rejects(grid, reason):
    ok, why, _ = layouts.structural_check(grid)
    assert not ok and reason in why


def test_validator_rejects_package_duplicates(planner_dir):
    ok, why, _ = layouts.validate(layouts.package_grids()["cramped_room"], H, 0)
    assert not ok and "package" in why


def test_test_families_are_structurally_distinct():
    assert not set(layouts.TEST_FAMILIES) & set(layouts.PRACTICE_FAMILIES)
    handoff = lambda fams: sum(f.startswith("split") for f in fams) / len(fams)
    assert handoff(layouts.TEST_FAMILIES) > handoff(layouts.PRACTICE_FAMILIES)


def test_test_instances_hide_seeds(env):
    insts = env.test_instances([987654, 123456])
    assert len(insts) == 2 and all(i.split == "test" for i in insts)
    for i in insts:
        assert "gen_seed" not in i.params["features"]
        assert "987654" not in i.instance_id and "123456" not in i.instance_id


def test_api_module_has_no_heavy_imports():
    """Policies import api; it must not pull in overcooked-ai (or anything with os access)."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(api))
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
           {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert mods <= {"__future__", "dataclasses", "typing"}
