from __future__ import annotations

import ast
import asyncio
import inspect
import json
from decimal import Decimal

import pytest

from skillforge.envs import ENV_NAMES
from skillforge.envs.invoices import api, baseline, driver, generator as gen, reference as ref
from skillforge.envs.invoices import reference_policy
from skillforge.sandbox import check_policy_code, detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")
needs_core_pr = pytest.mark.skipif("invoices" not in ENV_NAMES, reason="invoices not registered yet (core PR)")
INVOICE_IMPORTS = ["re", "json", "decimal", "datetime", "statistics"]  # added to the sandbox by the core PR


@pytest.fixture
def env(cfg):
    for m in INVOICE_IMPORTS:  # no-op once the core PR is merged
        if m not in cfg.experiment.sandbox.allowed_imports:
            cfg.experiment.sandbox.allowed_imports.append(m)
    from skillforge.envs.invoices import Env

    return Env(cfg)


def _docs(regime, seeds):
    for s in seeds:
        yield from gen.generate(s, regime)["docs"]


def D(x):
    return Decimal(str(x))


# ----------------------------------------------------------------- generator


def test_generation_is_deterministic_and_json_safe():
    a, b = gen.generate(1234, "practice"), gen.generate(1234, "practice")
    assert a == b and json.loads(json.dumps(a)) == a
    assert len(a["docs"]) == gen.BATCH_SIZE
    assert gen.generate(1235, "practice") != a


def test_params_never_contain_the_seed(env):
    seed = 1_987_654_321
    inst = env.test_instances([seed])[0]
    assert str(seed) not in json.dumps(inst.params)


def test_regimes_use_disjoint_templates():
    prac = {d["template"] for d in _docs("practice", range(1000, 1030))}
    test = {d["template"] for d in _docs("test", range(1, 31))}
    assert prac <= set(gen.PRACTICE_TEMPLATES) and test <= set(gen.TEST_TEMPLATES)
    assert len(prac) >= 15 and len(test) >= 8
    assert {gen.template(t).locale for t in test} >= {"CH", "IT", "PT", "SE"}


def test_ground_truth_arithmetic_and_flags():
    for regime, seeds in (("practice", range(1000, 1020)), ("test", range(1, 21))):
        for s in seeds:
            docs = gen.generate(s, regime)["docs"]
            seen = set()
            for d in docs:
                lines = sum(D(l["line_total"]) for l in d["lines"])
                disc = D(d["global_discount"]["amount"]) if d["global_discount"] else 0
                sub, tax, tot = D(d["printed_subtotal"]), D(d["taxes"]), D(d["printed_total"])
                consistent = sub + tax == tot and lines - disc == sub
                assert consistent == ("total_mismatch" not in d["flags"]), (s, d["number"])
                key = (d["vendor"], d["number"])
                assert (key in seen) == ("duplicate_number" in d["flags"]), (s, key)
                seen.add(key)
                assert (D(d["total"]) < 0) == (d["kind"] == "credit")
                assert all(D(l["quantity"]) > 0 and D(l["unit_price"]) > 0 for l in d["lines"])


def test_planted_error_rates():
    def rate(regime, seeds):
        docs = list(_docs(regime, seeds))
        return sum(bool(d["flags"]) for d in docs) / len(docs)

    p, t = rate("practice", range(1000, 1040)), rate("test", range(1, 41))
    assert 0.05 <= p <= 0.15 and t > p


def test_noise_only_touches_numbers():
    for d in list(_docs("test", [3, 4]))[:30]:
        clean, noisy = gen.render(d), gen.render(d, 99, "test")
        assert d["vendor"] in noisy and d["number"] in noisy
        flat = " ".join(noisy.split())  # misalignment only widens spaces
        for l in d["lines"]:
            if not l["wrap"]:
                assert l["description"] in flat
        assert len(noisy) >= len(clean)
    texts = [gen.render(d, 5, "test") for d in _docs("test", [3])]
    assert texts != [gen.render(d) for d in _docs("test", [3])]


def test_fmt_num_locales():
    assert gen.fmt_num("1234567.5", "us") == "1,234,567.50"
    assert gen.fmt_num("1234.5", "eu") == "1.234,50"
    assert gen.fmt_num("-1234.5", "fr") == "-1 234,50"
    assert gen.fmt_num("1234.5", "ch") == "1'234.50"
    assert gen.fmt_num("5.5", "eu", None) == "5,5" and gen.fmt_num("20", "us", None) == "20"


# ----------------------------------------------------------------- scoring


def _truths(seed=1000, regime="practice"):
    return [gen.truth(d) for d in gen.generate(seed, regime)["docs"]]


def test_perfect_predictions_score_one():
    t = _truths()
    q = ref.batch_quality(json.loads(json.dumps(t)), t)
    assert q["quality"] == 1 and q["field_f1"] == 1 and q["flag_f1"] == 1
    assert ref.score(q["quality"], 0.3) == 1.0


def test_empty_and_garbage_predictions_score_zero():
    t = _truths()
    for preds in ([None] * len(t), [{}] * len(t), ["x"] * len(t)):
        q = ref.batch_quality(preds, t)
        assert q["field_f1"] == 0
    assert ref.score(0.1, 0.3) == 0.0


def test_amount_and_text_comparison():
    assert ref._eq("total", "1234.50", "1234.5") and ref._eq("total", 1234.5, "1234.50")
    assert ref._eq("total", Decimal("-10.00"), "-10") and not ref._eq("total", "1234.51", "1234.50")
    assert not ref._eq("total", "1.234,50", "1234.50")  # the policy must normalize
    assert not ref._eq("total", True, "1") and not ref._eq("total", "nan", "1")
    assert ref._eq("vendor", "  northwind   TRADERS ltd ", "Northwind Traders Ltd")
    assert ref._eq("tax_rate", "5.5", "5.5") and ref._eq("quantity", 2, "2")


def test_line_matching_is_order_insensitive_and_penalizes_extras():
    t = _truths()
    doc = next(x for x in t if len(x["lines"]) >= 3)
    shuffled = dict(doc, lines=list(reversed(doc["lines"])))
    assert ref.score_document(shuffled, doc)["tp"] == ref.score_document(doc, doc)["tp"]
    extra = dict(doc, lines=doc["lines"] + doc["lines"][:1])
    s = ref.score_document(extra, doc)
    assert s["n_pred"] > s["n_true"] and s["tp"] == s["n_true"]


def test_spurious_flags_lower_the_score():
    t = _truths()
    perfect = ref.batch_quality(t, t)["quality"]
    noisy = [dict(x, flags=["total_mismatch", "duplicate_number"]) for x in t]
    assert ref.batch_quality(noisy, t)["quality"] < perfect


def test_baseline_is_weak_but_nonzero():
    for regime, s in (("practice", 1000), ("test", 3)):
        p = gen.generate(s, regime)
        texts = gen.realize(p, 11)
        q = ref.batch_quality(ref.baseline_predictions(texts), [gen.truth(d) for d in p["docs"]])["quality"]
        assert 0.05 < q < 0.5


def test_reference_policy_is_strong_in_process():
    for regime, seeds in (("practice", range(1000, 1004)), ("test", range(1, 5))):
        for s in seeds:
            p = gen.generate(s, regime)
            texts = gen.realize(p, 21)
            pol = reference_policy.Policy()
            preds = [pol.extract(t) for t in texts]
            q = ref.batch_quality(preds, [gen.truth(d) for d in p["docs"]])["quality"]
            assert q > 0.9, (regime, s, q)


# ----------------------------------------------------------------- no leaks


def test_task_spec_and_api_docs_do_not_leak_the_ground_truth(env):
    insts = env.practice_instances()[:3] + env.test_instances([77, 78])
    secret_sources = [inspect.getsource(reference_policy), inspect.getsource(baseline), inspect.getsource(ref)]
    api_docs = env.api_docs()
    for inst in insts:
        spec = env.task_spec(inst)
        for text in (spec, api_docs):
            assert "ground truth" not in text.lower()
            assert all(src[:400] not in text for src in secret_sources)
            for d in inst.params["docs"]:
                tr = gen.truth(d)
                assert json.dumps(tr) not in text and repr(tr) not in text
        # which documents carry planted errors is never hinted at in the task
        assert "total_mismatch" not in spec and "duplicate_number" not in spec and "flags" not in spec
    # the only expected output shown anywhere is the fixed, hand-written API example
    assert repr(api.EXAMPLE_OUTPUT) in api_docs


def test_sandbox_receives_only_texts(env, monkeypatch):
    from skillforge.envs.invoices import env as env_mod
    from skillforge.sandbox import SandboxResult

    seen = {}

    def fake_run_policy(code, drv, args, limits):
        seen["args"] = args
        return SandboxResult(True, result={"invalid": None, "predictions": [None] * len(args["texts"]),
                                           "errors": [], "n_failed": 0})

    monkeypatch.setattr(env_mod, "run_policy", fake_run_policy)
    inst = env.practice_instances()[0]
    env.dev_evaluate("class Policy: pass", inst)
    assert set(seen["args"]) == {"texts"}
    blob = json.dumps(seen["args"])
    for d in inst.params["docs"]:
        assert json.dumps(gen.truth(d)) not in blob
    assert "printed_total" not in blob and "flags" not in blob


def test_shared_code_never_imports_invoices():
    from pathlib import Path

    from skillforge import PACKAGE_ROOT

    for sub in ("harness", "arms", "forge", "llm", "sandbox"):
        for f in (Path(PACKAGE_ROOT) / sub).rglob("*.py"):
            tree = ast.parse(f.read_text())
            mods = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
            mods += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
            assert not [m for m in mods if m.startswith("skillforge.envs.invoices")], f


def test_api_module_is_light():
    tree = ast.parse(inspect.getsource(api))
    mods = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    mods += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert set(mods) <= {"__future__", "dataclasses"}


# ----------------------------------------------------------------- protocol and driver


def test_env_protocol_surface(env):
    from skillforge.envs.base import Environment

    assert isinstance(env, Environment)
    assert env.name == "invoices" and env.policy_methods == ("extract",)
    prac = env.practice_instances()
    assert len(prac) == 10 and all(i.split == "practice" for i in prac)
    assert len({i.instance_id for i in prac}) == 10
    test = env.test_instances([5, 6, 7])
    assert [i.split for i in test] == ["test"] * 3


def test_policies_pass_the_static_check(env):
    lim = env.limits()
    for mod in (reference_policy, baseline):
        chk = check_policy_code(inspect.getsource(mod), lim.allowed_imports, lim.extra_allowed_modules)
        assert chk.ok, chk.errors


def test_driver_jsonable_caps_and_converts():
    out = driver.jsonable({"total": Decimal("1.50"), "x": object(), "lines": list(range(500)),
                           "s": "a" * 10_000, "nan": float("nan"), 3: "non-str key"})
    assert out["total"] == "1.50" and out["x"] is None and len(out["lines"]) == driver.MAX_LIST
    assert len(out["s"]) == driver.MAX_STR and out["nan"] is None and 3 not in out
    json.dumps(out)


def test_driver_accepts_policy_with_or_without_batch_argument():
    class WithBatch:
        class Policy:
            def __init__(self, batch):
                self.n = batch.n_invoices

            def extract(self, text):
                return {"n": self.n}

    class Broken:
        class Policy:
            def __init__(self, batch):
                raise TypeError("bug inside __init__")

            def extract(self, text):
                return {}

    assert driver.run_batch(WithBatch, {"texts": ["a", "b"]})["predictions"] == [{"n": 2}, {"n": 2}]
    res = driver.run_batch(Broken, {"texts": ["a"]})
    assert "bug inside __init__" in res["invalid"]


def test_driver_isolates_per_invoice_failures():
    class Mod:
        class Policy:
            def __init__(self):
                self.n = 0

            def extract(self, text):
                self.n += 1
                if self.n == 2:
                    raise ValueError("boom")
                return "not a dict" if self.n == 3 else {"vendor": "v", "total": Decimal("1")}

    res = driver.run_batch(Mod, {"texts": ["a", "b", "c", "d"]})
    assert res["n_failed"] == 2 and res["predictions"][1] is None and res["predictions"][2] is None
    assert res["predictions"][3] == {"vendor": "v", "total": "1"}


# ----------------------------------------------------------------- end to end in the sandbox


@needs_os_sandbox
def test_reference_policy_end_to_end(env):
    for inst in (env.practice_instances()[0], env.test_instances([31337])[0]):
        r = env.evaluate(env.dry_run_policy_code(), inst, seed=123)
        assert r.valid and r.error is None and r.score > 0.85, (inst.instance_id, r.score, r.error)
        assert 0 <= r.score <= 1 and r.metrics["n_failed"] == 0
        assert r.metrics["quality"] > r.metrics["baseline_quality"]
        assert r.trajectory["env"] == "invoices" and len(r.trajectory["mistakes"]) <= 6


@needs_os_sandbox
def test_baseline_scores_zero_end_to_end(env):
    r = env.evaluate(inspect.getsource(baseline), env.practice_instances()[1], seed=5)
    assert r.valid and r.score == 0.0


@needs_os_sandbox
def test_dev_and_eval_use_different_noise(env):
    inst = env.practice_instances()[0]
    code = env.dry_run_policy_code()
    a, b = env.dev_evaluate(code, inst), env.evaluate(code, inst, seed=1)
    assert a.valid and b.valid and a.trajectory is None
    assert gen.realize(inst.params, gen.derive_seed("dev", inst.instance_id)) != \
        gen.realize(inst.params, gen.derive_seed("eval", 1))


@needs_os_sandbox
@pytest.mark.parametrize("code,kind", [
    ("class Policy:\n    def extract(self, text):\n        return 1 / 0\n", "extract_error"),
    ("class Policy:\n    def __init__(self):\n        raise RuntimeError('no')\n    def extract(self, t):\n"
     "        return {}\n", "invalid_policy"),
    ("import os\nclass Policy:\n    def extract(self, text):\n        return {}\n", "static_check"),
    ("class Policy:\n    def extract(self, text):\n        while True:\n            pass\n", "timeout"),
])
def test_invalid_policies_score_zero(env, code, kind):
    env.cfg.experiment.sandbox.timeout_s = 3
    r = env.dev_evaluate(code, env.practice_instances()[0])
    assert not r.valid and r.score == 0.0 and r.error_kind == kind, (r.error_kind, r.error)


@needs_os_sandbox
def test_partial_failures_are_reported_but_valid(env):
    code = ("class Policy:\n    def __init__(self):\n        self.n = 0\n"
            "    def extract(self, text):\n        self.n += 1\n        if self.n % 2:\n"
            "            raise KeyError('odd')\n        return {'vendor': text.splitlines()[0]}\n")
    r = env.dev_evaluate(code, env.practice_instances()[0])
    assert r.valid and r.error_kind == "extract_error" and "KeyError" in r.error
    assert r.metrics["n_failed"] == 13


@needs_os_sandbox
def test_validators_run_on_sample_texts(env):
    validators = ("def check(Policy, batch):\n    p = Policy(batch)\n    out = p.extract(batch.samples[0])\n"
                  "    return [] if isinstance(out, dict) else ['extract must return a dict']\n")
    msgs = env.run_validators(env.dry_run_policy_code(), env.practice_instances()[0], validators)
    assert msgs == []
    bad = env.run_validators("class Policy:\n    def __init__(self, batch):\n        pass\n"
                             "    def extract(self, t):\n        return 1\n",
                             env.practice_instances()[0], validators)
    assert bad == ["extract must return a dict"]


@needs_os_sandbox
@needs_core_pr
def test_plugs_into_unchanged_harness_dry_run_all_arms(cfg):
    from skillforge.harness.run_test import run_test

    rows, _ = asyncio.run(run_test(cfg, "invoices", dry_run=True))
    assert rows and all(r["valid"] and not r["infra_error"] and 0 <= r["score"] <= 1 for r in rows)
