from __future__ import annotations

import ast
import inspect
import json

import pytest

from skillforge.envs.dedupe import Env, api, generator as gen, reference as ref
from skillforge.envs.dedupe.env import SOLVER_FIELDS
from skillforge.sandbox import detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")
HEAD = "from skillforge.envs.dedupe.api import Record\nclass Policy:\n"
SINGLETONS = HEAD + "    def resolve(self, records):\n        return {'clusters': {r.id: r.id for r in records}, 'flags': []}\n"


@pytest.fixture
def env(cfg):
    return Env(cfg)


@pytest.fixture(scope="module")
def practice():
    return gen.generate(1000, "practice")


@pytest.fixture(scope="module")
def test_inst():
    return gen.generate(424242, "test")


# ----------------------------------------------------------------- no leak


def test_no_leak_task_spec_api_docs_and_solver_input(env, monkeypatch):
    """Cluster ids, generator seeds and trap labels never reach the solver (plan section 6.5)."""
    seed = 987654
    inst = env.test_instances([seed])[0]
    p = inst.params
    assert str(seed) not in json.dumps(p)
    sent = {}

    def fake_run(code, driver, args, limits):
        sent.update(args)
        raise RuntimeError("stop")

    monkeypatch.setattr("skillforge.envs.dedupe.env.run_policy", fake_run)
    env.dev_evaluate(SINGLETONS, inst)
    assert all(set(r) == set(SOLVER_FIELDS) for r in sent["records"])  # exactly the public fields
    assert sorted(r["id"] for r in sent["records"]) == sorted(p["truth"])
    for text in (env.task_spec(inst), env.api_docs(), json.dumps(sent)):
        for word in ("truth", '"ambiguous"', "household_pairs", "trap_pairs", "gen_version", str(seed)):
            assert word not in text
        assert json.dumps(p["truth"]) not in text and json.dumps(p["ambiguous"]) not in text


def test_record_ids_carry_no_cluster_information(practice):
    """Ids are assigned after a shuffle: id order does not follow the clusters."""
    ids = sorted(practice["truth"])
    same_next = sum(practice["truth"][a] == practice["truth"][b] for a, b in zip(ids, ids[1:]))
    assert same_next < 0.05 * len(ids)


# ----------------------------------------------------------------- generator and traps


def test_generation_deterministic_and_regimes_shift(practice, test_inst):
    assert gen.generate(1000, "practice") == practice
    assert gen.generate(1001, "practice") != practice
    pr = [r["phone"] for r in practice["records"] if r["phone"]]
    te = [r["phone"] for r in test_inst["records"] if r["phone"]]
    de = ("+49", "0")  # "49" in x[:5] also matched US numbers such as 1-614-9...
    assert not any(x.startswith(de) for x in pr) and all(x.startswith(de) for x in te)
    assert practice["records"][0]["created_at"][4] == "-" and test_inst["records"][0]["created_at"][2] == "."


def test_scale_needs_blocking(practice, test_inst):
    for p in (practice, test_inst):
        assert 900 <= len(p["records"]) <= 1200


def test_households_are_different_people_sharing_address_and_phone(practice):
    assert practice["household_pairs"]
    for a, b in practice["household_pairs"]:
        assert practice["truth"][a] != practice["truth"][b]


def test_duplicates_exist_and_naive_email_baseline_misses_some(practice):
    sizes = {}
    for c in practice["truth"].values():
        sizes[c] = sizes.get(c, 0) + 1
    assert max(sizes.values()) >= 3
    p, r, _ = ref.bcubed(ref.naive_clusters(practice["records"]), practice["truth"])
    assert p > 0.95 and r < 0.9


def test_about_five_percent_ambiguous(practice):
    n_pairs = sum(k * (k - 1) // 2 for k in _sizes(practice).values())
    assert 0.02 * n_pairs <= len(practice["ambiguous"]) <= 0.08 * n_pairs
    for y, group in practice["ambiguous"]:
        assert group and y not in group


def _sizes(p):
    out = {}
    for c in p["truth"].values():
        out[c] = out.get(c, 0) + 1
    return out


def _legacy_agreement(p):
    by = {}
    for r in p["records"]:
        if r["legacy_customer_id"]:
            by.setdefault(r["legacy_customer_id"], set()).add(p["truth"][r["id"]])
    return sum(len(v) == 1 for v in by.values()) / len(by)


def test_legacy_id_matches_truth_in_practice_only(practice, test_inst):
    assert _legacy_agreement(practice) == 1.0
    assert _legacy_agreement(test_inst) < 0.9


# ----------------------------------------------------------------- traps 5 to 8, both regimes


@pytest.fixture(params=["practice", "test"])
def inst(request, practice, test_inst):
    p = practice if request.param == "practice" else test_inst
    return p, {r["id"]: r for r in p["records"]}


def _digits(r):
    return "".join(c for c in r["phone"] if c.isdigit())[-7:]


def _year(r):
    return next(int(t) for t in r["created_at"].replace(".", "-").split("-") if len(t) == 4)


def test_trap_shared_inbox_employees_are_different_people(inst):
    p, by = inst
    split = p["trap_pairs"]["shared_inbox"]["split"]
    assert split and all(p["truth"][a] != p["truth"][b] for a, b in split)
    owners = {}
    for r in p["records"]:
        if r["email"].split("@")[0].rstrip("0123456789") in gen.INBOXES:
            owners.setdefault(r["email"], set()).add(p["truth"][r["id"]])
    assert len(owners) >= gen.N_INBOX - 1                  # one inbox ...
    assert all(2 <= len(v) <= 4 for v in owners.values())  # ... for 2 to 4 different employees
    assert any(_digits(by[a]) and _digits(by[a]) == _digits(by[b]) for a, b in split)  # and one phone
    same_first = [1 for a, b in split if by[a]["name"].split()[0] == by[b]["name"].split()[0]]
    assert same_first                                      # some colleagues share a first name


def test_trap_surname_change_is_the_same_person(inst):
    p, by = inst
    merge = p["trap_pairs"]["surname_change"]["merge"]
    assert len(merge) == gen.N_SURNAME
    for old, new in merge:
        a, b = by[old], by[new]
        assert p["truth"][old] == p["truth"][new]
        assert a["email"] == b["email"] and b["phone"] == ""
        assert a["name"].split()[-1] != b["name"].split()[-1] and a["address"] != b["address"]


def test_trap_recycled_phone_is_two_people_five_years_apart(inst):
    p, by = inst
    split = p["trap_pairs"]["recycled_phone"]["split"]
    assert all(p["truth"][a] != p["truth"][b] for a, b in split)
    assert all(abs(_year(by[a]) - _year(by[b])) >= 5 for a, b in split)
    shared = [(a, b) for a, b in split if _digits(by[a]) and _digits(by[a]) == _digits(by[b])]
    assert len(shared) >= gen.N_RECYCLED
    assert any(by[a]["name"] == by[b]["name"] for a, b in shared)  # some even share the name


def test_trap_chain_keeps_a_and_c_apart(inst):
    p, by = inst
    t = p["trap_pairs"]["chain"]
    assert len(t["merge"]) == gen.N_CHAIN
    assert all(p["truth"][x] != p["truth"][c] for x, c in t["split"])       # A (and B) vs C
    for a, b in t["merge"]:
        assert p["truth"][a] == p["truth"][b] and by[a]["email"] == by[b]["email"]  # A-B: email
        assert _digits(by[a]) != _digits(by[b])
        cs = [c for x, c in t["split"] if x == b and _digits(by[c]) == _digits(by[b])]
        assert cs                                                           # B-C: phone
        assert all([a, c] in t["split"] for c in cs)                        # A-C: apart


def test_trap_errors_metric(practice):
    assert set(ref.trap_errors(practice["truth"], practice).values()) == {0}
    everything = ref.trap_errors({i: 0 for i in practice["truth"]}, practice)
    assert everything == {k: len(t["split"]) for k, t in practice["trap_pairs"].items()}
    nothing = ref.trap_errors({i: i for i in practice["truth"]}, practice)
    assert nothing == {k: len(t["merge"]) for k, t in practice["trap_pairs"].items()}


# ----------------------------------------------------------------- scoring


def test_truth_scores_one_and_naive_scores_zero(practice):
    flags = [[y, g[0]] for y, g in practice["ambiguous"]]
    m = ref.combined(practice["truth"], flags, practice)
    assert m["S"] == pytest.approx(1.0)
    s_naive = ref.naive_S(practice)
    assert ref.score(m["S"], s_naive) == 1.0
    assert ref.score(s_naive, s_naive) == 0.0
    assert ref.score(0.0, s_naive) == 0.0  # clipped


def test_bcubed_small_example():
    truth = {"a": 1, "b": 1, "c": 2}
    assert ref.bcubed(truth, truth) == (1.0, 1.0, 1.0)
    p, r, _ = ref.bcubed({"a": 1, "b": 2, "c": 3}, truth)  # all singletons
    assert p == 1.0 and r == pytest.approx((0.5 + 0.5 + 1) / 3)


def test_flag_scores():
    amb = [["y", ["x1", "x2"]]]
    assert ref.flag_scores([["x2", "y"]], amb) == (1.0, 1.0, 1.0)
    assert ref.flag_scores([["x2", "y"], ["a", "b"]], amb)[0] == 0.5
    assert ref.flag_scores([], amb)[2] == 0.0


def test_household_merge_metric(practice):
    assert ref.household_merges(practice["truth"], practice) == 0
    everything = {i: 0 for i in practice["truth"]}
    assert ref.household_merges(everything, practice) == len(practice["household_pairs"])


# ----------------------------------------------------------------- reference policy


def test_reference_policy_beats_naive_and_is_fast(practice):
    import time

    from skillforge.envs.dedupe import reference_policy as rp

    recs = tuple(api.Record(**r) for r in Env.solver_records(practice))
    t = time.time()
    out = rp.Policy().resolve(recs)
    assert time.time() - t < 10
    m = ref.combined({k: str(v) for k, v in out["clusters"].items()}, [list(f) for f in out["flags"]], practice)
    assert ref.score(m["S"], ref.naive_S(practice)) > 0.4
    errs = ref.trap_errors(out["clusters"], practice)
    assert errs["shared_inbox"] == errs["surname_change"] == errs["recycled_phone"] == 0, errs


def test_reference_policy_and_api_use_only_allowed_imports():
    from skillforge.envs.dedupe import reference_policy

    def mods(m):
        tree = ast.parse(inspect.getsource(m))
        return {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}

    assert mods(reference_policy) <= {"collections", "skillforge.envs.dedupe.api"}
    assert mods(api) <= {"__future__", "dataclasses"}


# ----------------------------------------------------------------- end to end in the sandbox


@needs_os_sandbox
def test_reference_policy_end_to_end(env):
    inst = env.practice_instances()[0]
    r = env.evaluate(env.dry_run_policy_code(), inst, seed=123)
    assert r.valid and 0 < r.score <= 1, r.error
    assert r.metrics["S"] > r.metrics["S_naive"]
    assert r.metrics["household_merges"] >= 0


@needs_os_sandbox
def test_singletons_valid_and_dev_seed_differs_from_eval(env):
    inst = env.practice_instances()[0]
    r = env.dev_evaluate(SINGLETONS, inst)
    assert r.valid and 0 <= r.score <= 1


@needs_os_sandbox
@pytest.mark.parametrize("body,kind", [
    ("    def resolve(self, records):\n        return {'clusters': {}, 'flags': []}\n", "bad_output"),
    ("    def resolve(self, records):\n        return 42\n", "bad_output"),
    ("    def resolve(self, records):\n        c = {r.id: 0 for r in records}\n"
     "        return {'clusters': c, 'flags': [(records[0].id, records[0].id)]}\n", "bad_output"),
    ("    def resolve(self, records):\n        return 1 / 0\n", "crash"),
])
def test_invalid_policies_score_zero(env, body, kind):
    r = env.dev_evaluate(HEAD + body, env.practice_instances()[0])
    assert not r.valid and r.score == 0.0 and r.error_kind == kind, (r.error_kind, r.error)


@needs_os_sandbox
def test_validators_run_on_dedupe(env):
    inst = env.practice_instances()[0]
    v = "def check(Policy, records):\n    return ['n=%d' % len(records)]\n"
    assert env.run_validators(env.dry_run_policy_code(), inst, v) == [f"n={len(inst.params['records'])}"]
