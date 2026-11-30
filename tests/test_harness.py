from __future__ import annotations

import asyncio
import json

import pytest

from skillforge.arms import ArmSpec
from skillforge.arms.b_docs import CorpusTooShort, build_b_docs, corpus_paragraphs
from skillforge.arms.context import build_arms, render_skill
from skillforge.envs.base import EvalResult, Instance
from skillforge.harness import prompts
from skillforge.harness.runner import Job, run_jobs
from skillforge.harness.solve import SolveError, solve
from skillforge.llm.client import CallContext, LLMClient, SpendLimitExceeded
from skillforge.llm.mock import MockTransport, make_message
from skillforge.prereg import PreregError
from skillforge.sandbox import detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")
POLICY = "class Policy:\n    def action(self, state, i):\n        return 'STAY'\n"


# ----------------------------------------------------------------- the Phase 3 acceptance test


@needs_os_sandbox
def test_dry_run_one_instance_one_repeat_completes_for_all_arms(cfg):
    from skillforge.harness.run_test import run_test

    rows, out = asyncio.run(run_test(cfg, "overcooked", dry_run=True))
    labels = {r["label"] for r in rows}
    assert labels == {"A", "B_docs", "C0@v1", "C1@v1", "C1@v3", "C1@v5", "D"}
    assert len(rows) == 7 and all(r["valid"] and not r["infra_error"] for r in rows)
    assert all(r["score"] > 0 and r["final_source"] == "submit" and r["dev_calls"] == 1 for r in rows)
    assert {r["model"] for r in rows if r["arm"] == "D"} == {cfg.experiment.teacher_model}
    run = json.loads((cfg.runs_dir / "dry_run" / "test").glob("*/run.json").__next__().read_text())
    assert run["arms"]["B_docs"]["context_tokens"] <= 2000
    # dry runs keep their own ledger, never the real spend ledger
    assert (cfg.runs_dir / "dry_run" / "calls.jsonl").exists()
    assert not (cfg.runs_dir / "calls.jsonl").exists()


@needs_os_sandbox
def test_practice_dry_run(cfg):
    from skillforge.harness.run_practice import run_practice

    rows, _ = asyncio.run(run_practice(cfg, "overcooked", ["A", "C1"], instances=[0], repeats=1,
                                       dry_run=True, snapshots=[2]))
    assert {r["label"] for r in rows} == {"A", "C1@v2"}
    assert all(r["valid"] and r["split"] == "practice" for r in rows)


def test_real_test_run_refuses_without_preregistration(cfg, tmp_path, monkeypatch):
    from skillforge import prereg
    from skillforge.harness import run_test as rt

    monkeypatch.setattr(prereg, "PREREG_DIR", tmp_path / "prereg")
    with pytest.raises(PreregError):
        rt.check_preregistration("overcooked", cfg, prereg_dir=tmp_path / "prereg")
    with pytest.raises(ValueError, match="dry-run only"):
        asyncio.run(rt.run_test(cfg, "overcooked", dry_run=False, n_instances=1))


def test_real_run_refuses_missing_contexts(cfg, tmp_path):
    from skillforge.arms.context import ContextMissing

    with pytest.raises(ContextMissing):
        build_arms(cfg, "overcooked", ["C1"], dry_run=False, root=tmp_path)
    with pytest.raises(ContextMissing):
        build_arms(cfg, "overcooked", ["B_docs"], dry_run=False, root=tmp_path)


# ----------------------------------------------------------------- solve loop (no sandbox)


class FakeEnv:
    name = "fake"

    def __init__(self):
        self.dev_calls = 0

    def api_docs(self):
        return "API DOCS"

    def task_spec(self, inst):
        return f"TASK {inst.instance_id}"

    def dev_evaluate(self, code, inst):
        self.dev_calls += 1
        return EvalResult(score=1.0, valid=True, metrics={"soups_per_episode": [1, 1, 1]})

    def evaluate(self, code, inst, seed):
        return EvalResult(score=2.0, valid=True)


INST = Instance(env="fake", instance_id="i0", split="practice")


def arm(cfg, name="A", context=None) -> ArmSpec:
    ex = cfg.experiment
    if name == "D":
        return ArmSpec("D", ex.teacher_model, "competitor", ex.effort.competitor, None)
    return ArmSpec(name, ex.student_model, "student", ex.effort.student, context)


def tool(name, code=POLICY, i=0):
    return {"type": "tool_use", "id": f"t{i}", "name": name, "input": {"code": code}}


def scripted(turns):
    """turns: list of (content, stop_reason). Returns a transport replaying them in order."""
    it = iter(turns)

    def respond(p):
        content, stop = next(it)
        return make_message(model=p["model"], content=content, stop_reason=stop)

    return MockTransport(respond)


def run_solve(cfg, transport, a=None, env=None):
    client = LLMClient(cfg, transport=transport)
    env = env or FakeEnv()
    res = asyncio.run(solve(client, env, INST, a or arm(cfg), phase="dev", eval_sem=asyncio.Semaphore(1)))
    return res, env, transport


def test_submit_ends_solve_and_history_is_append_only(cfg):
    t = scripted([([tool(prompts.RUN_DEV)], "tool_use"), ([tool(prompts.SUBMIT, i=1)], "tool_use")])
    res, env, t = run_solve(cfg, t)
    assert res.final_source == "submit" and res.final_code == POLICY and env.dev_calls == 1
    r1, r2 = t.requests
    assert r2["messages"][: len(r1["messages"])] == r1["messages"]  # prefix preserved
    assert r1["system"] == r2["system"] and r1["tools"] == r2["tools"]
    assert r1["tool_choice"] == {"type": "auto"}  # forced tool choice 400s on Fable 5.2
    assert r1["output_config"] == {"effort": cfg.experiment.effort.student}
    # incremental cache: the breakpoint follows the newest block on every turn
    assert r1["cache_control"] == r2["cache_control"] == {"type": "ephemeral"}
    fb = json.loads(r2["messages"][-1]["content"][0]["content"])
    assert fb == {"score": 1.0, "valid": True, "soups_per_episode": [1, 1, 1], "run_dev_calls_remaining": 3}


def test_run_dev_budget_is_enforced(cfg):
    n = cfg.experiment.max_tool_calls
    t = scripted([([tool(prompts.RUN_DEV, i=k)], "tool_use") for k in range(n + 3)])
    res, env, t = run_solve(cfg, t)
    assert env.dev_calls == n and len(res.dev_calls) == n
    last = t.requests[-1]["messages"][-1]["content"][0]
    assert last["is_error"] and "budget exhausted" in last["content"]
    assert res.final_source == "last_run_dev" and res.turns == n + 3


def test_nudge_then_code_block_fallback(cfg):
    text = f"Here it is:\n```python\n{POLICY}```"
    t = scripted([([{"type": "text", "text": "thinking aloud"}], "end_turn"),
                  ([{"type": "text", "text": text}], "end_turn")])
    res, _, t = run_solve(cfg, t)
    assert res.nudged and t.requests[1]["messages"][-1]["content"] == prompts.NUDGE
    assert res.final_source == "final_text" and res.final_code.strip() == POLICY.strip()


def test_refusal_is_invalid_and_not_evaluated(cfg):
    t = scripted([([{"type": "text", "text": "no"}], "refusal")])
    client = LLMClient(cfg, transport=t)
    env = FakeEnv()
    env.evaluate = lambda *a: pytest.fail("a refusal must not be evaluated")
    rows = asyncio.run(run_jobs(client, env, [Job(arm(cfg), INST, 0, 1)], phase="dev",
                                out=cfg.runs_dir / "x", save_replays=False, hide_seeds=True, meta={}))
    assert rows[0]["score"] == 0.0 and rows[0]["valid"] is False and rows[0]["refused"]
    assert "eval_seed" not in rows[0]


def test_truncated_tool_call_gets_error_result(cfg):
    t = scripted([([tool(prompts.SUBMIT)], "max_tokens"), ([tool(prompts.SUBMIT, i=1)], "tool_use")])
    res, _, t = run_solve(cfg, t)
    err = t.requests[1]["messages"][-1]["content"][0]
    assert err["is_error"] and "max_tokens" in err["content"]
    assert res.final_source == "submit" and res.turns == 2


def test_arms_differ_only_in_context_model_and_effort(cfg):
    reqs = {}
    for name, ctx in [("A", None), ("C0", "SKILL TEXT"), ("D", None)]:
        t = scripted([([tool(prompts.SUBMIT)], "tool_use")])
        run_solve(cfg, t, a=arm(cfg, name, ctx))
        reqs[name] = t.requests[0]
    a, c, d = reqs["A"], reqs["C0"], reqs["D"]
    assert a["messages"] == c["messages"] == d["messages"] and a["tools"] == c["tools"] == d["tools"]
    assert a["system"] == d["system"]
    sa, sc = a["system"][0]["text"], c["system"][0]["text"]
    assert sc == sa + "\n## Reference material\nSKILL TEXT\n"
    assert d["model"] == cfg.experiment.teacher_model and d["output_config"]["effort"] == cfg.experiment.effort.competitor


def test_solve_never_calls_evaluate(cfg):
    env = FakeEnv()
    env.evaluate = lambda *a: pytest.fail("solve must only use dev_evaluate")
    t = scripted([([tool(prompts.RUN_DEV)], "tool_use"), ([tool(prompts.SUBMIT, i=1)], "tool_use")])
    run_solve(cfg, t, env=env)


def test_spend_limit_aborts_run_and_marks_infra_error(cfg):
    cfg.runtime.max_usd = 0.0001
    big = lambda p: make_message(model=p["model"], content=[tool(prompts.RUN_DEV)], stop_reason="tool_use",
                                 input_tokens=200_000, output_tokens=10_000)
    client = LLMClient(cfg, transport=MockTransport(big))
    with pytest.raises(SpendLimitExceeded):
        asyncio.run(run_jobs(client, FakeEnv(), [Job(arm(cfg), INST, 0, 1)], phase="dev",
                             out=cfg.runs_dir / "x", save_replays=False, hide_seeds=True, meta={}))
    row = json.loads((cfg.runs_dir / "x" / "results.jsonl").read_text().splitlines()[0])
    assert row["infra_error"] and row["score"] is None


def test_solve_error_carries_partial(cfg):
    def boom(p):
        raise RuntimeError("down")

    client = LLMClient(cfg, transport=MockTransport(boom))
    with pytest.raises(SolveError) as e:
        asyncio.run(solve(client, FakeEnv(), INST, arm(cfg), phase="dev", eval_sem=asyncio.Semaphore(1)))
    assert e.value.partial.final_source == "error"


# ----------------------------------------------------------------- contexts and B_docs


def test_render_skill_package(tmp_path):
    d = tmp_path / "v1"
    (d / "snippets").mkdir(parents=True)
    (d / "SKILL.md").write_text("# Skill\nDo X.")
    (d / "validators.py").write_text("def check(code):\n    return []\n")
    (d / "snippets" / "dist.py").write_text("def dist(a, b):\n    return abs(a - b)\n")
    (d / "examples").mkdir()  # legacy directory: never rendered
    (d / "examples" / "a.py").write_text(POLICY)
    text = render_skill(d)
    assert text.index("# Skill") < text.index("validators.py") < text.index("Snippet: dist.py")
    assert "def dist" in text and "class Policy" not in text


def test_b_docs_cut_to_target_never_over(cfg):
    from skillforge.envs.overcooked.env import API_MODULE

    client = LLMClient(cfg, transport=MockTransport())  # no real counter -> estimated tokens
    for target in (800, 3000, 9000):
        text, n = asyncio.run(build_b_docs(client, cfg, "overcooked", target, API_MODULE, phase="dev"))
        assert n <= target and n > target * 0.9
    with pytest.raises(CorpusTooShort):
        asyncio.run(build_b_docs(client, cfg, "overcooked", 10_000_000, API_MODULE, phase="dev"))


def test_b_docs_corpus_is_generic():
    """No strategy distilled from traces: nothing from the reference policy or the partner text."""
    from skillforge.config import load_config
    from skillforge.envs.overcooked.env import API_MODULE, PARTNER_DESCRIPTION

    text = "\n\n".join(corpus_paragraphs("overcooked", load_config(), API_MODULE))
    assert "reference_policy" not in text and "feeder" not in text.lower()
    assert PARTNER_DESCRIPTION[:60] not in text


def test_count_tokens_logged_at_zero_cost(cfg):
    calls = []

    async def counter(p):
        calls.append(p)
        return 50 if "system" in p else 8

    client = LLMClient(cfg, transport=MockTransport(), token_counter=counter)
    n = asyncio.run(client.count_text_tokens(CallContext(role="util"), "claude-haiku-5-5", "hello"))
    assert n == 42 and len(calls) == 2
    rec = json.loads(client.ledger_path.read_text().splitlines()[-1])
    assert rec["cost_usd"] == 0.0 and rec["extra"]["kind"] == "count_tokens"


def test_prereg_hashes_b_docs_corpus(cfg):
    from skillforge.prereg import code_hashes

    h = code_hashes("overcooked", cfg)
    assert any(k.startswith("skillforge/envs/overcooked/b_docs_corpus/") and k.endswith(".md") for k in h)
    assert "skillforge/harness/solve.py" in h and "skillforge/harness/prompts.py" in h


def test_unknown_or_unbuilt_env(cfg):
    from skillforge.envs import make_env

    with pytest.raises(ValueError):
        make_env("chess", cfg)
    assert make_env("jobshop", cfg).name == "jobshop"  # found by convention, no registry edit
