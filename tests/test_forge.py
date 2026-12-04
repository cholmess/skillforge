from __future__ import annotations

import asyncio
import builtins
import json
from pathlib import Path

import pytest

from skillforge.envs.base import EvalResult, Instance
from skillforge.forge import mentor as mentor_mod
from skillforge.forge.run_forge import ForgeFailed, run_forge
from skillforge.forge.skill import (V1_SECTIONS, SkillFormatError, format_files, parse_files,
                                    static_problems, validate)
from skillforge.forge.traces import IsolationError, load_round, practice_path
from skillforge.harness.dry_run import _package_text
from skillforge.sandbox import detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")
POLICY = "class Policy:\n    def __init__(self, layout):\n        pass\n    def action(self, state, i):\n        return 'STAY'\n"


# ----------------------------------------------------------------- package format


def test_parse_files_roundtrip():
    files = parse_files(_package_text(POLICY))
    assert set(files) == {"SKILL.md", "validators.py", "snippets/distance.py"}
    assert parse_files(format_files(files)) == files


@pytest.mark.parametrize("text,err", [
    ('<file path="examples/a.py">x</file><file path="examples/b.py">x</file>', "SKILL.md"),
    ('<file path="SKILL.md">x</file><file path="examples/a.py">x</file>', "not allowed"),
    ('<file path="SKILL.md">x</file><file path="snippets/sub/a.py">x</file>', "not allowed"),
    ('<file path="SKILL.md">x</file><file path="../evil.py">x</file>', "not allowed"),
    ('<file path="SKILL.md">x</file><file path="runs/test/x.py">x</file>', "not allowed"),
])
def test_parse_files_rejects(text, err):
    with pytest.raises(SkillFormatError, match=err):
        parse_files(text)


def test_code_fences_are_stripped():
    files = parse_files('<file path="SKILL.md">s</file>'
                        '<file path="snippets/a.py">\n```python\nx = 1\n```\n</file>'
                        '<file path="snippets/b.py">y = 2</file>')
    assert files["snippets/a.py"] == "x = 1\n"


# ----------------------------------------------------------------- fast fake env for the pipeline


class FakeEnv:
    """Deterministic, sandbox-free env. Score = number of 'GOOD' markers in the code (max 3)."""

    name = "overcooked"  # reuses config sections; never touches the real Overcooked env
    policy_methods = ("action",)

    def __init__(self, validator_reply=None):
        self.validator_reply = validator_reply or []
        self.validator_calls: list[tuple[str, str]] = []  # (instance id, policy code)
        self.insts = [Instance(env="overcooked", instance_id=f"p{i}", split="practice") for i in range(13)]

    def practice_instances(self):
        return list(self.insts)

    def task_spec(self, inst):
        return f"TASK {inst.instance_id}\n```\nX1 2X\n```"

    def api_docs(self):
        return "API"

    def dry_run_policy_code(self):
        return POLICY + "# GOOD GOOD\n"

    def _score(self, code):
        return float(min(code.count("GOOD"), 3))

    def dev_evaluate(self, code, inst):
        return EvalResult(score=self._score(code), valid=True)

    def evaluate(self, code, inst, seed):
        return EvalResult(score=self._score(code), valid=True)

    def run_validators(self, code, inst, validators):
        self.validator_calls.append((inst.instance_id, code))
        return list(self.validator_reply)


@pytest.fixture
def small(cfg):
    cfg.experiment.mentor_rounds = 2
    cfg.experiment.forge.round_instances["overcooked"] = [0, 1]
    cfg.experiment.forge.validation_instances["overcooked"] = [0]
    # The mock mentor writes the same package every time, so it can never improve the score:
    # tests of the pipeline mechanics use the no-regression-only gate (improvement is tested below).
    cfg.experiment.forge.require_improvement = False
    cfg.experiment.forge.round_repeats = 2
    return cfg


def test_forge_dry_run_pipeline(small):
    out = asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv()))
    rec = json.loads(out.read_text())
    root = Path(rec["contexts_root"]) / "overcooked"
    assert root.is_relative_to(small.runs_dir / "dry_run")  # never the real contexts/
    for v in (1, 2, 3):
        man = json.loads((root / "C1" / f"v{v}" / "manifest.json").read_text())
        assert man["version"] == v and (v == 1 or man["parent"] == v - 1)
    assert (root / "C0" / "v1" / "SKILL.md").read_text() == (root / "C1" / "v1" / "SKILL.md").read_text()
    assert len(rec["rounds"]) == 2 and all(r["accepted"] for r in rec["rounds"])
    # C0 and C1 both practiced in every round; C1 with the current version
    for r in rec["rounds"]:
        assert set(r["round_scores"]) == {f"C1@v{r['version'] - 1}", "C0@v1"}
    bd = json.loads((root / "B_docs" / "manifest.json").read_text())
    assert bd["tokens"] <= bd["target_tokens"]
    with pytest.raises(ForgeFailed, match="already exists"):
        asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv(), contexts_root=root.parent))


def test_real_forge_requires_preregistration(cfg, tmp_path):
    from skillforge import prereg

    with pytest.raises(prereg.PreregError):
        asyncio.run(run_forge(cfg, "overcooked", dry_run=False, env=FakeEnv(), prereg_dir=tmp_path / "nothing"))


def test_mentor_never_reads_test_outputs(small, monkeypatch):
    """Spec §4.4: the mentor builds its input only from runs/practice/. Plant bait in runs/test/
    and in runs/dry_run/test/, record every file the forge opens, and check none is under test/."""
    for d in (small.runs_dir / "test" / "r1", small.runs_dir / "dry_run" / "test" / "r1"):
        d.mkdir(parents=True)
        (d / "results.jsonl").write_text(json.dumps({"bait": True}) + "\n")
    opened: list[str] = []
    real_open, real_read = builtins.open, Path.read_text

    def spy_open(file, *a, **k):
        opened.append(str(file))
        return real_open(file, *a, **k)

    def spy_read(self, *a, **k):
        opened.append(str(self))
        return real_read(self, *a, **k)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(Path, "read_text", spy_read)
    asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv()))
    runs = str(small.runs_dir.resolve())
    reads = [Path(p).as_posix() for p in opened if str(Path(p).resolve()).startswith(runs)]  # "/" on Windows too
    assert reads, "spy saw no reads under runs/"
    assert not [p for p in reads if "/test/" in p], [p for p in reads if "/test/" in p]
    trace_reads = [p for p in reads if "/transcripts/" in p or p.endswith("results.jsonl")]
    assert trace_reads and all("/practice/" in p for p in trace_reads)


def test_practice_path_guard(cfg):
    practice_path(cfg.runs_dir / "practice" / "x", cfg, dry_run=False)
    for bad in (cfg.runs_dir / "test" / "x", cfg.runs_dir / "practice" / ".." / "test",
                cfg.runs_dir / "dry_run" / "practice" / "x"):
        with pytest.raises(IsolationError):
            practice_path(bad, cfg, dry_run=False)
    with pytest.raises(IsolationError):
        load_round(cfg.runs_dir / "test" / "r1", cfg, dry_run=False)


def test_invalid_mentor_package_carries_forward(small, monkeypatch):
    """A mentor whose packages fail validation is rejected each attempt; v_k+1 = v_k."""
    from skillforge.harness import dry_run

    good = _package_text(POLICY)
    # a mentor that ships a complete policy as a snippet is rejected every time
    bad = good.replace('<file path="snippets/distance.py">', f'<file path="snippets/policy.py">\n{POLICY}</file>\n'
                       '<file path="snippets/distance.py">')
    calls = {"n": 0}

    def text_for(code):
        calls["n"] += 1
        return good if calls["n"] == 1 else bad  # teacher good, every mentor attempt bad

    monkeypatch.setattr(dry_run, "_package_text", text_for)
    small.experiment.mentor_rounds = 1
    out = asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv()))
    rec = json.loads(out.read_text())
    rnd = rec["rounds"][0]
    assert not rnd["accepted"] and len(rnd["attempts"]) == small.experiment.forge.max_attempts
    root = Path(rec["contexts_root"]) / "overcooked" / "C1"
    man = json.loads((root / "v2" / "manifest.json").read_text())
    assert man["carried_forward"] and (root / "v2" / "SKILL.md").read_text() == (root / "v1" / "SKILL.md").read_text()
    assert "rejected" in rnd["attempts"][0]["feedback"]
    assert "class Policy" in rnd["attempts"][0]["feedback"]


def test_regression_gate_rejects_then_accepts(small, monkeypatch):
    """Candidate regresses on an instance v_k solved -> gate feedback to the mentor -> retry."""
    real = mentor_mod.run_practice
    gate_runs = []

    async def fake(*a, out_name=None, **k):
        rows, path = await real(*a, out_name=out_name, **k)
        if out_name and "_gate" in out_name:
            gate_runs.append(out_name)
            if out_name.endswith("gate1"):  # first candidate regresses everywhere
                rows = [{**r, "score": 0.0} for r in rows]
        return rows, path

    monkeypatch.setattr(mentor_mod, "run_practice", fake)
    small.experiment.mentor_rounds = 1
    rec = json.loads(asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv())).read_text())
    rnd = rec["rounds"][0]
    assert gate_runs == ["round1_gate1", "round1_gate2"]
    assert rnd["accepted"] and len(rnd["attempts"]) == 2
    assert "Regression gate failed" in rnd["attempts"][0]["feedback"]
    assert rnd["attempts"][1]["info"]["gate"]["candidate"] == {"p0": 2.0, "p1": 2.0}
    assert rnd["attempts"][1]["info"]["gate"]["candidate_runs"] == {"p0": [2.0, 2.0], "p1": [2.0, 2.0]}


def test_gate_rejects_candidate_that_loses_solved_instance(small):
    """Gate logic in isolation: baseline solved p0; candidate scoring below threshold fails."""
    rows = [{"label": "C1@v1", "instance_id": "p0", "score": 2.0}, {"label": "C1@v1", "instance_id": "p1", "score": 0.0},
            {"label": "C0@v1", "instance_id": "p1", "score": 3.0}]
    assert mentor_mod.solved(rows, 1.0) == {"p0": 2.0}  # C0 rows never count for C1's gate


def _gate(base, cand, **kw):
    args = dict(threshold=3.5, max_regression_frac=0.1, require_improvement=True, min_improvement=0.0,
                confidence=0.9, resamples=500)
    return mentor_mod.check_gate(base, cand, **{**args, **kw})


def test_gate_regression_is_relative_to_baseline_mean():
    """On a map where doing nothing already clears the threshold (corridor: 4.0 > 3.5), dropping
    from 5 to 4 is still a regression, because the floor is v_k's own mean."""
    ok, fb, info = _gate({"corr": [5.0, 5.0, 5.0]}, {"corr": [4.0, 4.0, 4.0]}, require_improvement=False)
    assert not ok and info["regressed"] == ["corr"] and "corr" in fb
    ok, _, _ = _gate({"corr": [5.0, 5.0, 5.0]}, {"corr": [4.8, 4.7, 4.9]}, require_improvement=False)
    assert ok  # within the 10% tolerance


def test_gate_requires_measurable_improvement():
    same = {"a": [5.0, 6.0, 5.5], "b": [10.0, 11.0, 10.0]}
    ok, fb, info = _gate(same, same)
    assert not ok and "No measurable improvement" in fb and info["p_improvement"] < 0.9
    better = {"a": [7.0, 7.0, 7.5], "b": [11.5, 12.0, 11.5]}
    ok, fb, info = _gate(same, better)
    assert ok and fb is None and info["mean_improvement"] > 1 and info["p_improvement"] >= 0.9
    # a gain within the noise is not enough
    noisy_base = {"a": [0.0, 6.0, 3.0]}
    ok, _, _ = _gate(noisy_base, {"a": [1.0, 6.0, 3.5]}, max_regression_frac=0.5)
    assert not ok


def test_gate_hides_holdout_maps_in_feedback():
    base = {"seen": [5.0, 5.0], "secret-map": [6.0, 6.0]}
    cand = {"seen": [5.0, 5.0], "secret-map": [1.0, 1.0]}
    ok, fb, info = _gate(base, cand, hidden={"secret-map"}, require_improvement=False)
    assert not ok and info["regressed"] == ["secret-map"]
    assert "secret-map" not in fb and "held-out" in fb


def test_improvement_test_is_deterministic_and_handles_no_overlap():
    import math

    d1 = mentor_mod.improvement_test({"a": [1.0, 2.0]}, {"a": [2.0, 3.0]}, min_improvement=0, resamples=200)
    d2 = mentor_mod.improvement_test({"a": [1.0, 2.0]}, {"a": [2.0, 3.0]}, min_improvement=0, resamples=200)
    assert d1 == d2 and d1[0] == 1.0
    diff, p = mentor_mod.improvement_test({"a": [1.0]}, {"b": [2.0]}, min_improvement=0, resamples=10)
    assert math.isnan(diff) and p == 0.0


def test_pick_traces_lowest_and_highest_repeat():
    recs = [{"row": {"instance_id": "p0", "score": s, "repeat": n}} for n, s in enumerate([3.0, 1.0, 2.0])]
    recs.append({"row": {"instance_id": "p1", "score": 4.0, "repeat": 0}})
    got = [(r["row"]["instance_id"], r["row"]["score"]) for r in mentor_mod.pick_traces(recs)]
    assert got == [("p0", 1.0), ("p0", 3.0), ("p1", 4.0)]


def test_forge_without_improvement_carries_forward(small):
    """With the improvement requirement, a mentor that changes nothing is never accepted."""
    small.experiment.forge.require_improvement = True
    small.experiment.mentor_rounds = 1
    rec = json.loads(asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv())).read_text())
    rnd = rec["rounds"][0]
    assert not rnd["accepted"] and len(rnd["attempts"]) == small.experiment.forge.max_attempts
    assert all("No measurable improvement" in a["feedback"] for a in rnd["attempts"])
    man = json.loads((Path(rec["contexts_root"]) / "overcooked" / "C1" / "v2" / "manifest.json").read_text())
    assert man["carried_forward"]


def test_mentor_gets_history_holdout_and_repeats(small, monkeypatch):
    """Round 2's prompt holds round 1's history; held-out maps are run but never named to the mentor."""
    from skillforge.forge import author as author_mod

    small.experiment.forge.holdout_instances["overcooked"] = [5]
    prompts: list[str] = []
    real_author = mentor_mod.author

    async def spy(client, ctx, **kw):
        prompts.append(kw["first_user"])
        return await real_author(client, ctx, **kw)

    monkeypatch.setattr(mentor_mod, "author", spy)
    rec = json.loads(asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv())).read_text())
    assert len(prompts) == 2
    assert "No earlier rounds" in prompts[0] and "Round 1: v1 -> v2" in prompts[1]
    assert all("p5" not in p for p in prompts) and "Held-out maps (not shown to you)" in prompts[0]
    r1 = rec["rounds"][0]
    assert r1["holdout_run"] and set(r1["round_runs"]["C1_holdout"]) == {"p5"}
    assert all(len(v) == 2 for v in r1["round_runs"]["C1"].values())  # round_repeats
    gate = r1["attempts"][-1]["info"]["gate"]
    assert set(gate["candidate"]) == {"p0", "p1", "p5"}
    assert author_mod.parse_new_tips("<new_tips>\n- a\n* b\n\n</new_tips>") == ["a", "b"]


def test_mentor_new_tips_cap(small, monkeypatch):
    from skillforge.harness import dry_run

    real = dry_run._package_text
    many = "<new_tips>\n" + "\n".join(f"- tip {i}" for i in range(5)) + "\n</new_tips>"
    calls = {"n": 0}

    def text_for(code):
        calls["n"] += 1
        t = real(code)
        return t if calls["n"] == 1 else t.replace("<new_tips></new_tips>", many)

    monkeypatch.setattr(dry_run, "_package_text", text_for)
    small.experiment.mentor_rounds = 1
    rec = json.loads(asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv())).read_text())
    rnd = rec["rounds"][0]
    assert not rnd["accepted"] and "limit is 3" in rnd["attempts"][0]["feedback"]


def test_holdout_must_not_overlap_round_instances(cfg):
    from pydantic import ValidationError

    from skillforge.config import ForgeConfig

    d = cfg.experiment.forge.model_dump()
    d["holdout_instances"] = {"overcooked": [d["round_instances"]["overcooked"][0]]}
    with pytest.raises(ValidationError, match="overlaps round_instances"):
        ForgeConfig(**d)


# ----------------------------------------------------------------- end to end on Overcooked


@needs_os_sandbox
def test_overcooked_forge_dry_run_then_test_dry_run(cfg):
    """Forge dry run on the real env (reduced rounds), then the test dry run uses those contexts."""
    from skillforge.harness.run_test import run_test

    cfg.experiment.mentor_rounds = 1
    cfg.experiment.skill_snapshots = [1, 2]
    cfg.experiment.forge.round_instances["overcooked"] = [8]
    cfg.experiment.forge.validation_instances["overcooked"] = [8]
    out = asyncio.run(run_forge(cfg, "overcooked", dry_run=True))
    rec = json.loads(out.read_text())
    assert rec["rounds"][0]["accepted"]
    v1 = json.loads((Path(rec["contexts_root"]) / "overcooked" / "C1" / "v1" / "manifest.json").read_text())
    assert v1["validation"]["ok"] and v1["validation"]["validators_checked_on"] == [
        "oc-practice-pkg-cramped_room"]  # validators.py ran on the teacher's working policy
    for f in (Path(rec["contexts_root"]) / "overcooked").rglob("*"):
        assert not f.is_file() or "class Policy" not in f.read_text(), f
    rows, _ = asyncio.run(run_test(cfg, "overcooked", dry_run=True, contexts_root=Path(rec["contexts_root"])))
    by = {r["label"]: r for r in rows}
    assert set(by) == {"A", "B_docs", "C0@v1", "C1@v1", "C1@v2", "D"}
    assert all(r["valid"] for r in rows)


# ----------------------------------------------------------------- "course, not solutions" rules


SKILL_MD = "\n\n".join(f"## {s}\ntext" for s in V1_SECTIONS) + "\n"
VALIDATORS = ("def check(Policy, layout):\n    p = Policy(layout)\n"
              "    action = p.action(None, 0)  # using the policy is fine\n    return []\n")


def _pkg(**extra):
    return {"SKILL.md": SKILL_MD, "validators.py": VALIDATORS,
            "snippets/dist.py": "def dist(a, b):\n    return abs(a[0] - b[0]) + abs(a[1] - b[1])\n", **extra}


def _problems(cfg, files, sections=V1_SECTIONS):
    probs, _ = static_problems(files, cfg, allowed_imports=list(cfg.experiment.sandbox.allowed_imports),
                               extra_allowed_modules=["skillforge.envs.overcooked.api"],
                               methods=("action",), required_sections=sections)
    return probs


def test_clean_package_passes(cfg):
    assert _problems(cfg, _pkg()) == []


@pytest.mark.parametrize("files,where", [
    ({"snippets/p.py": POLICY}, "snippets/p.py"),
    ({"validators.py": VALIDATORS + "\n" + POLICY}, "validators.py"),
    ({"SKILL.md": SKILL_MD + "\n```python\n" + POLICY + "```\n"}, "SKILL.md code block"),
    ({"SKILL.md": SKILL_MD + "\n```\n" + POLICY + "```\n"}, "SKILL.md code block"),        # untagged
    ({"SKILL.md": SKILL_MD + "\n```python\nclass Policy:\n    ...more\n```\n"}, "SKILL.md"),  # unparseable
    ({"snippets/p.py": "class Agent:\n    def action(self, s, i):\n        return 'STAY'\n"}, "action()"),
    ({"snippets/p.py": "Policy = dict\n"}, "binds Policy"),
    ({"snippets/p.py": "def make():\n    class Policy:\n        pass\n    return Policy\n"}, "class Policy"),
])
def test_validate_rejects_policies_anywhere(cfg, files, where):
    probs = _problems(cfg, _pkg(**files))
    assert probs and any(where in p for p in probs), probs
    assert any("must not contain a complete policy" in p for p in probs)


def test_validate_rejects_long_snippet(cfg):
    fc = cfg.experiment.forge
    long = "\n".join(f"x{i} = {i}" for i in range(fc.snippet_max_lines + 1)) + "\n"
    probs = _problems(cfg, _pkg(**{"snippets/long.py": long}))
    assert any("snippets/long.py has" in p and f"at most {fc.snippet_max_lines}" in p for p in probs)
    ok = "\n\n".join(f"x{i} = {i}" for i in range(fc.snippet_max_lines)) + "\n"  # blank lines do not count
    assert _problems(cfg, _pkg(**{"snippets/ok.py": ok})) == []


def test_validate_rejects_package_over_code_cap(cfg):
    fc = cfg.experiment.forge
    snip = "\n".join(f"y{i} = {i}" for i in range(fc.snippet_max_lines)) + "\n"
    files = _pkg(**{f"snippets/s{k}.py": snip for k in range(5)})  # each snippet is within its own limit
    probs = _problems(cfg, files)
    assert len(probs) == 1 and f"the limit is {fc.package_max_code_lines}" in probs[0], probs
    # SKILL.md code blocks count too
    md = SKILL_MD + "\n```python\n" + "\n".join(f"z{i} = {i}" for i in range(fc.package_max_code_lines)) + "\n```\n"
    assert any("the limit is" in p for p in _problems(cfg, {**_pkg(), "SKILL.md": md}))


def test_validate_other_static_rules(cfg):
    probs = _problems(cfg, _pkg(**{f"snippets/s{k}.py": "a = 1\n" for k in range(7)}))
    assert any("at most 6" in p for p in probs)
    assert any("import of 'os'" in p for p in _problems(cfg, _pkg(**{"snippets/o.py": "import os\n"})))
    assert any("does not parse" in p for p in _problems(cfg, _pkg(**{"snippets/o.py": "def (:\n"})))
    assert any("top-level function check" in p for p in _problems(cfg, _pkg(**{"validators.py": "x = 1\n"})))
    assert any("'## Tips'" in p for p in _problems(cfg, _pkg(), sections=(*V1_SECTIONS, "Tips")))
    md_map = SKILL_MD + "\n```\nXXPXX\nO 1 D\n```\n"  # a map is not code
    assert _problems(cfg, {**_pkg(), "SKILL.md": md_map}) == []


def test_validators_run_on_teacher_policies(cfg):
    env = FakeEnv()
    pols = [(env.insts[0], POLICY + "# teacher-0\n"), (env.insts[2], POLICY + "# teacher-2\n")]
    rep = asyncio.run(validate(_pkg(), env, cfg, token_count=10, eval_sem=asyncio.Semaphore(2),
                               teacher_policies=pols, required_sections=V1_SECTIONS))
    assert rep.ok and rep.validators_checked_on == ["p0", "p2"]
    assert [c for _, c in env.validator_calls] == [c for _, c in pols]
    assert "teacher-" not in json.dumps(rep.to_json())  # ids only, never code
    bad = FakeEnv(validator_reply=["validators: check() failed: boom"])
    rep = asyncio.run(validate(_pkg(), bad, cfg, token_count=10, eval_sem=asyncio.Semaphore(2),
                               teacher_policies=pols, required_sections=V1_SECTIONS))
    assert not rep.ok and "validators.py failed on a working policy for p0" in rep.problems[0]
    rep = asyncio.run(validate(_pkg(), env, cfg, token_count=10, eval_sem=asyncio.Semaphore(2),
                               teacher_policies=[], required_sections=V1_SECTIONS))
    assert rep.ok and rep.note and "not executed" in rep.note


def test_teacher_policies_never_written_into_packages(small):
    """The teacher's working practice policies check validators.py but never reach a package,
    its manifest, forge.json or anything else under the contexts root."""
    marker = "TEACHER_ONLY_POLICY_MARKER"

    class MarkedEnv(FakeEnv):
        def dry_run_policy_code(self):
            return POLICY + f"# GOOD GOOD {marker}\n"

    env = MarkedEnv()
    out = asyncio.run(run_forge(small, "overcooked", dry_run=True, env=env))
    rec = json.loads(out.read_text())
    assert rec["teacher"]["validator_policies_from"] == ["p0"]
    assert env.validator_calls and all(marker in c for _, c in env.validator_calls)  # they were used
    root = Path(rec["contexts_root"]) / "overcooked"
    files = [f for f in root.rglob("*") if f.is_file()]
    assert files
    for f in files:
        text = f.read_text()
        assert marker not in text and "class Policy" not in text, f
    for v in (1, 2, 3):
        assert not (root / "C1" / f"v{v}" / "examples").exists()


def test_forge_skips_b_docs_when_not_an_arm(small):
    small.experiment.arms = ["A", "C0", "C1", "D"]
    small.experiment.mentor_rounds = 1
    rec = json.loads(asyncio.run(run_forge(small, "overcooked", dry_run=True, env=FakeEnv())).read_text())
    assert rec["b_docs"] is None
    assert not (Path(rec["contexts_root"]) / "overcooked" / "B_docs").exists()


def test_pilot_config_loads_from_env_var(monkeypatch):
    from skillforge import REPO_ROOT
    from skillforge.config import load_config

    monkeypatch.setenv("SKILLFORGE_CONFIG", "config.pilot.yaml")
    c = load_config()
    ex = c.experiment
    assert ex.teacher_model == "claude-opus-5-5" and ex.arms == ["A", "C0", "C1", "D"]
    assert ex.mentor_rounds == 2 and ex.skill_snapshots == [1, 3] and ex.repeats == 1
    assert ex.envs.overcooked.correct_threshold == 3.5 and c.runtime.max_usd == 10.0
    for m in (ex.teacher_model, ex.student_model):  # real runs refuse to start with null prices
        rates = c.pricing[m].model_dump()
        assert all(rates[k] is not None for k in ("input", "output", "cache_write", "cache_read"))
    # practice round / validation indices are generated layouts only (package layouts come after them)
    n_gen = ex.envs.overcooked.n_practice_generated
    assert all(i < n_gen for i in ex.forge.round_instances["overcooked"] + ex.forge.validation_instances["overcooked"])
    monkeypatch.delenv("SKILLFORGE_CONFIG")
    assert load_config().experiment.teacher_model == load_config(REPO_ROOT / "config.yaml").experiment.teacher_model
