from __future__ import annotations

import asyncio
import builtins
import json
from pathlib import Path

import pytest

from skillforge.envs.base import EvalResult, Instance
from skillforge.forge import mentor as mentor_mod
from skillforge.forge.run_forge import ForgeFailed, run_forge
from skillforge.forge.skill import SkillFormatError, format_files, parse_files
from skillforge.forge.traces import IsolationError, load_round, practice_path
from skillforge.harness.dry_run import _package_text
from skillforge.sandbox import detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")
POLICY = "class Policy:\n    def __init__(self, layout):\n        pass\n    def action(self, state, i):\n        return 'STAY'\n"


# ----------------------------------------------------------------- package format


def test_parse_files_roundtrip():
    files = parse_files(_package_text(POLICY))
    assert set(files) == {"SKILL.md", "validators.py", "examples/a.py", "examples/b.py"}
    assert parse_files(format_files(files)) == files


@pytest.mark.parametrize("text,err", [
    ('<file path="examples/a.py">x</file><file path="examples/b.py">x</file>', "SKILL.md"),
    ('<file path="SKILL.md">x</file><file path="examples/a.py">x</file>', "2-5 examples"),
    ('<file path="SKILL.md">x</file><file path="../evil.py">x</file>', "not allowed"),
    ('<file path="SKILL.md">x</file><file path="runs/test/x.py">x</file>', "not allowed"),
])
def test_parse_files_rejects(text, err):
    with pytest.raises(SkillFormatError, match=err):
        parse_files(text)


def test_code_fences_are_stripped():
    files = parse_files('<file path="SKILL.md">s</file>'
                        '<file path="examples/a.py">\n```python\nx = 1\n```\n</file>'
                        '<file path="examples/b.py">y = 2</file>')
    assert files["examples/a.py"] == "x = 1\n"


# ----------------------------------------------------------------- fast fake env for the pipeline


class FakeEnv:
    """Deterministic, sandbox-free env. Score = number of 'GOOD' markers in the code (max 3)."""

    name = "overcooked"  # reuses config sections; never touches the real Overcooked env

    def __init__(self):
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
        return []


@pytest.fixture
def small(cfg):
    cfg.experiment.mentor_rounds = 2
    cfg.experiment.forge.round_instances["overcooked"] = [0, 1]
    cfg.experiment.forge.validation_instances["overcooked"] = [0]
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
    reads = [p for p in opened if str(Path(p).resolve()).startswith(runs)]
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

    good = _package_text(POLICY + "# GOOD GOOD\n")
    bad = _package_text(POLICY)  # examples score 0 < example_min_score -> validation fails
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


def test_gate_rejects_candidate_that_loses_solved_instance(small):
    """Gate logic in isolation: baseline solved p0; candidate scoring below threshold fails."""
    rows = [{"label": "C1@v1", "instance_id": "p0", "score": 2.0}, {"label": "C1@v1", "instance_id": "p1", "score": 0.0},
            {"label": "C0@v1", "instance_id": "p1", "score": 3.0}]
    assert mentor_mod.solved(rows, 1.0) == {"p0": 2.0}  # C0 rows never count for C1's gate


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
    assert v1["validation"]["ok"] and all(
        s >= 1.0 for ex in v1["validation"]["example_scores"].values() for s in ex.values())
    rows, _ = asyncio.run(run_test(cfg, "overcooked", dry_run=True, contexts_root=Path(rec["contexts_root"])))
    by = {r["label"]: r for r in rows}
    assert set(by) == {"A", "B_docs", "C0@v1", "C1@v1", "C1@v2", "D"}
    assert all(r["valid"] for r in rows)
