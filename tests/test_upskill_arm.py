"""Arm U: Haiku + a skill built by an external tool (HKUDS UpSkill), imported verbatim."""

from __future__ import annotations

import importlib.util
import json

import pytest

from skillforge import REPO_ROOT
from skillforge.arms.context import ContextMissing, build_arms

_spec = importlib.util.spec_from_file_location("upskill_kit", REPO_ROOT / "scripts" / "upskill_kit.py")
kit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kit)


def test_arm_u_uses_the_imported_text_verbatim_on_the_student_model(cfg, tmp_path):
    d = tmp_path / "overcooked" / "U"
    d.mkdir(parents=True)
    (d / "context.md").write_text("EXTERNAL SKILL TEXT\n")
    (u,) = build_arms(cfg, "overcooked", ["U"], dry_run=False, root=tmp_path)
    assert (u.label, u.model, u.role) == ("U", cfg.experiment.student_model, "student")
    assert u.context == "EXTERNAL SKILL TEXT\n" and u.validators is None and u.snapshot is None


def test_arm_u_refuses_a_real_run_without_a_skill(cfg, tmp_path):
    with pytest.raises(ContextMissing):
        build_arms(cfg, "overcooked", ["U"], dry_run=False, root=tmp_path)
    (u,) = build_arms(cfg, "overcooked", ["U"], dry_run=True, root=tmp_path)
    assert u.context_source == "dry-run placeholder"


def test_arms_never_share_context(cfg, tmp_path):
    """U gets only UpSkill's text; C0/C1 get only SkillForge's; A and D get nothing."""
    (tmp_path / "overcooked" / "U").mkdir(parents=True)
    (tmp_path / "overcooked" / "U" / "context.md").write_text("UPSKILL-ONLY-MARKER")
    for arm, k in (("C0", 1), ("C1", 1)):
        d = tmp_path / "overcooked" / arm / f"v{k}"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("SKILLFORGE-ONLY-MARKER")
    specs = {s.label: s for s in build_arms(cfg, "overcooked", ["A", "C0", "C1", "U", "D"], dry_run=False,
                                            snapshots=[1], root=tmp_path)}
    assert specs["A"].context is None and specs["D"].context is None
    assert "SKILLFORGE" not in specs["U"].context
    assert "UPSKILL" not in specs["C0@v1"].context and "UPSKILL" not in specs["C1@v1"].context


def test_import_concatenates_skill_files_and_records_cost(tmp_path, monkeypatch):
    src = tmp_path / "skill_001"
    src.mkdir()
    (src / "a_domain.md").write_text("domain knowledge")
    (src / "b_steps.md").write_text("step by step")
    monkeypatch.setattr(kit, "REPO_ROOT", tmp_path / "repo")
    assert kit.main(["import", str(src), "--cost-usd", "3.5"]) == 0
    dest = tmp_path / "repo" / "contexts" / "overcooked" / "U"
    text = (dest / "context.md").read_text()
    assert text.index("domain knowledge") < text.index("step by step")
    man = json.loads((dest / "manifest.json").read_text())
    assert man["generation_cost_usd"] == 3.5 and len(man["sources"]) == 2
    assert kit.main(["import", str(src)]) == 1  # no silent overwrite


def _line(mid, model, out, cwd="/kit/room-a", ts="2026-11-30T18:40:00.000Z", **usage):
    return json.dumps({"type": "assistant", "cwd": cwd, "timestamp": ts,
                       "message": {"id": mid, "model": model, "usage": {"output_tokens": out, **usage}}})


def test_cost_dedupes_transcript_calls_and_prices_them_from_config(cfg, tmp_path):
    haiku = cfg.experiment.student_model
    proj = tmp_path / "projects" / "-kit-upskill-room-a"
    proj.mkdir(parents=True)
    (proj / "s1.jsonl").write_text("\n".join([
        _line("m1", haiku, 10, input_tokens=1000),
        _line("m1", haiku, 500, input_tokens=1000),               # same response, final block
        _line("m2", haiku, 100, input_tokens=5, cache_read_input_tokens=2000),
        _line("m3", "<synthetic>", 0, input_tokens=0),
        _line("m4", "some-unpriced-model", 7, input_tokens=7),
        json.dumps({"type": "user", "message": {"content": "hi"}}), "not json",
    ]) + "\n")
    (proj / "s2.jsonl").write_text(_line("m1", haiku, 500, input_tokens=1000) + "\n"       # resumed copy
                                   + _line("m0", haiku, 9, ts="2026-11-29T10:00:00.000Z", input_tokens=9) + "\n")
    files = kit._scoped_files([str(tmp_path / "projects")], "upskill", ".jsonl")
    calls = kit.transcript_calls(files, since="2026-11-30T00:00")
    assert sorted(c["output_tokens"] for c in calls) == [7, 100, 500]
    res = kit.price_calls(calls, cfg.pricing)
    p = cfg.pricing[haiku]
    want = (1005 * p.input + 600 * p.output + 2000 * p.cache_read) / 1e6
    assert res["total_usd"] == pytest.approx(want) and res["unpriced_models"] == ["some-unpriced-model"]
    assert res["n_calls"] == 3 and res["by_model_usd"][haiku] == pytest.approx(want)


def test_import_takes_the_cost_from_a_cost_log(tmp_path, monkeypatch):
    src = tmp_path / "skill_001"
    src.mkdir()
    (src / "SKILL.md").write_text("skill")
    log = tmp_path / "cost_log.json"
    log.write_text(json.dumps({"total_usd": 1.25, "by_model_usd": {"m": 1.25}, "unpriced_models": [], "n_calls": 4}))
    monkeypatch.setattr(kit, "REPO_ROOT", tmp_path / "repo")
    assert kit.main(["import", str(src), "--cost-log", str(log), "--cost-usd", "2"]) == 1
    assert kit.main(["import", str(src), "--cost-log", str(log)]) == 0
    man = json.loads((tmp_path / "repo" / "contexts" / "overcooked" / "U" / "manifest.json").read_text())
    assert man["generation_cost_usd"] == 1.25 and man["generation_cost_source"] == "transcripts"
