from __future__ import annotations

import builtins
import json
import math
from pathlib import Path

import pytest

from skillforge.analysis import economics as econ
from skillforge.analysis.build import analyze_env, build
from skillforge.analysis.stats import Bootstrap, instance_means

INSTANCES = [f"oc-test-{i:02d}" for i in range(6)]
LABELS = {"A": ("A", None, "claude-haiku-5-5"), "B_docs": ("B_docs", None, "claude-haiku-5-5"),
          "C0@v1": ("C0", 1, "claude-haiku-5-5"), "C1@v1": ("C1", 1, "claude-haiku-5-5"),
          "C1@v5": ("C1", 5, "claude-haiku-5-5"), "D": ("D", None, "claude-fable-5-2")}


def _row(label, iid, rep, score, **kw):
    arm, snap, model = LABELS[label]
    r = {"arm": arm, "label": label, "snapshot": snap, "model": model, "instance_id": iid, "split": "test",
         "repeat": rep, "score": score, "valid": score is not None and score > 0, "infra_error": False,
         "final_source": "submit", "context_tokens": None}
    r.update(kw)
    return r


def _ledger(run_id, label, iid, rep, in_tok, out_tok, cost=None):
    arm, snap, model = LABELS[label]
    return {"run_id": run_id, "model": model, "role": "competitor" if arm == "D" else "student", "arm": arm,
            "instance_id": iid, "phase": "test", "extra": {"snapshot": snap, "repeat": rep},
            "input_tokens": in_tok, "output_tokens": out_tok, "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0, "cost_usd": cost, "dry_run": False}


# ----------------------------------------------------------------- statistics


def test_paired_contrast_detects_consistent_difference():
    means = {"X": {i: 1.0 + k for k, i in enumerate(INSTANCES)}, "Y": {i: float(k) for k, i in enumerate(INSTANCES)}}
    c = Bootstrap(means).contrast("X", "Y")
    assert c["diff"] == pytest.approx(1.0) and c["ci"] == pytest.approx([1.0, 1.0])
    assert c["excludes_zero"] and "higher" in c["verdict"]
    # Unpaired, instance spread (0..5) would swamp a difference of 1; paired it is exact.
    assert Bootstrap(means).mean_ci("X")["ci"][1] - Bootstrap(means).mean_ci("X")["ci"][0] > 1


def test_no_difference_is_never_called_higher():
    means = {"X": {i: (1.0 if k % 2 else 0.0) for k, i in enumerate(INSTANCES)},
             "Y": {i: (0.0 if k % 2 else 1.0) for k, i in enumerate(INSTANCES)}}
    c = Bootstrap(means).contrast("X", "Y")
    assert not c["excludes_zero"] and "no detectable difference" in c["verdict"]
    assert "superior" not in c["verdict"]


def test_instance_means_exclude_infra_errors_and_average_repeats():
    rows = [_row("A", "i", 0, 1.0), _row("A", "i", 1, 3.0), _row("A", "i", 2, None, infra_error=True)]
    assert instance_means(rows) == {"A": {"i": 2.0}}


def test_bootstrap_is_reproducible():
    means = {"X": {i: float(k * k) for k, i in enumerate(INSTANCES)}}
    assert Bootstrap(means).mean_ci("X") == Bootstrap(means).mean_ci("X")


# ----------------------------------------------------------------- economics


def test_costs_recomputed_per_call_with_tiers(cfg):
    small = _ledger("r", "A", "i", 0, 1000, 100)
    big = _ledger("r", "A", "i", 0, 200_000, 100)  # above Haiku's 100K tier
    costs, complete = econ.solve_costs(cfg, [small, big])
    hp = cfg.pricing["claude-haiku-5-5"]
    expect = (1000 * hp.input + 100 * hp.output + 200_000 * hp.long_input + 100 * hp.long_output) / 1e6
    assert complete and costs[("A", None, "i", 0)] == pytest.approx(expect)


def test_unpriced_calls_make_costs_unavailable(cfg):
    cfg.pricing = {}
    costs, complete = econ.solve_costs(cfg, [_ledger("r", "A", "i", 0, 10, 10)])
    assert not complete
    a = econ.arm_costs([_row("A", "i", 0, 2.0)], costs, complete, 1.0)["A"]
    assert a["total"] is None and a["per_correct"] is None and a["correct_rate"] == 1.0


@pytest.mark.parametrize("c0,cf,ch,status", [
    (10.0, 1.0, 0.5, "break_even"),
    (10.0, 1.0, None, "no_break_even"),     # Haiku+skill never correct: quality threshold not met
    (10.0, 0.5, 0.5, "no_break_even"),      # not cheaper per correct result
    (10.0, None, 0.5, "undefined"),
    (None, 1.0, 0.5, "unavailable"),
])
def test_break_even_cases(c0, cf, ch, status):
    be = econ.break_even(c0, cf, ch)
    assert be["status"] == status
    if status == "break_even":
        assert be["n_star"] == math.ceil(10.0 / 0.5) == 20
        assert [r["skill_cheaper"] for r in be["at_tasks"]] == [True, True, True]
    else:
        assert be["n_star"] is None and be["reason"]


# ----------------------------------------------------------------- end to end


def _synthetic_run(cfg, run_id="20990101T000000Z-test"):
    """A complete fake test run: C1@v5 beats A by 2 on every instance, matches D; Haiku is cheap."""
    d = cfg.runs_dir / "test" / run_id
    (d / "replays" / "D").mkdir(parents=True)
    rows, ledger = [], []
    base = {"A": 3.0, "B_docs": 3.2, "C0@v1": 4.0, "C1@v1": 4.0, "C1@v5": 5.0, "D": 5.0}
    for k, iid in enumerate(INSTANCES):
        for label, s in base.items():
            for rep in range(2):
                rows.append(_row(label, iid, rep, s + (k % 3) * 0.5))
                tok = (40_000, 8_000) if label == "D" else (30_000, 6_000)
                ledger.append(_ledger(run_id, label, iid, rep, *tok))
        (d / "replays" / "D" / f"{iid}_r0.json").write_text(json.dumps({"env": "overcooked", "frames": []}))
    (d / "run.json").write_text(json.dumps({"run_id": run_id, "env": "overcooked", "repeats": 2,
                                            "instances": INSTANCES, "git_head": "abc"}))
    (d / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    forge_id = "20981231T000000Z-forge"
    for _ in range(20):
        ledger.append({**_ledger(forge_id, "D", None, None, 50_000, 10_000), "role": "teacher", "arm": None})
    cfg.runs_dir.mkdir(parents=True, exist_ok=True)
    (cfg.runs_dir / "calls.jsonl").write_text("\n".join(json.dumps(r) for r in ledger) + "\n")
    forge = cfg.runs_dir / "forge.json"
    forge.write_text(json.dumps({"run_id": forge_id}))
    return d, forge


def test_analyze_env_end_to_end(cfg, tmp_path, monkeypatch):
    # an empty prereg dir: the repo's own prereg/overcooked (a real freeze) must not leak in
    monkeypatch.setattr("skillforge.analysis.build.PREREG_DIR", tmp_path / "prereg")
    cfg.experiment.envs.overcooked.correct_threshold = 4.0
    run_dir, forge = _synthetic_run(cfg)
    r = analyze_env(cfg, "overcooked", run_dir, forge, dry_run=False, out_dir=tmp_path / "public")
    by = {a["label"]: a for a in r["arms"]}
    assert [a["label"] for a in r["arms"]] == ["A", "B_docs", "C0@v1", "C1@v1", "C1@v5", "D"]
    assert by["C1@v5"]["mean"] == pytest.approx(5.5)
    up = r["contrasts"]["uplift"]
    assert up["diff"] == pytest.approx(2.0) and up["excludes_zero"]
    gap = r["contrasts"]["gap_to_frontier"]
    assert gap["diff"] == pytest.approx(0.0) and not gap["excludes_zero"]
    assert not r["contrasts"]["noise_check_C1v1_vs_C0"]["excludes_zero"]
    assert [p["snapshot"] for p in r["learning_curve"]] == [1, 5]
    be = r["economics"]["break_even"]
    assert be["status"] == "break_even" and be["C_H"] < be["C_F"]
    assert be["n_star"] == math.ceil(be["C0"] / (be["C_F"] - be["C_H"]))
    assert by["A"]["cost"]["correct"] == 4  # scores 3.0 / 3.5 / 4.0 per instance; only 4.0 counts
    assert r["replays"][0]["files"] == {"D": f"/replays/overcooked/{INSTANCES[0]}/D.json"}
    assert (tmp_path / "public" / "replays" / "overcooked" / INSTANCES[0] / "D.json").exists()
    assert r["prereg"] == {"frozen": False}
    assert "superior" not in json.dumps(r)


def test_build_never_reads_test_seeds(cfg, tmp_path, monkeypatch):
    """Analysis may read prereg/<env>/frozen.json and MANIFEST, never test_seeds.json."""
    from skillforge import prereg

    cfg.experiment.envs.overcooked.correct_threshold = 4.0
    pdir = tmp_path / "prereg"
    prereg.freeze("overcooked", cfg, prereg_dir=pdir)
    monkeypatch.setattr("skillforge.analysis.build.PREREG_DIR", pdir)
    _synthetic_run(cfg)
    opened = []
    real_open, real_read = builtins.open, Path.read_text
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real_open(f, *a, **k))[1])
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (opened.append(str(self)), real_read(self, *a, **k))[1])
    out = build(cfg, dry_run=False, envs=("overcooked",), out_dir=tmp_path / "public")
    res = json.loads(real_read(out))
    p = res["envs"]["overcooked"]["prereg"]
    assert p["frozen"] and p["verifies_now"] and len(p["manifest_sha256"]) == 64
    assert not [f for f in opened if f.endswith("test_seeds.json")]


def test_missing_ledger_records_are_not_zero_cost(cfg, tmp_path):
    cfg.experiment.envs.overcooked.correct_threshold = 4.0
    run_dir, forge = _synthetic_run(cfg)
    (cfg.runs_dir / "calls.jsonl").write_text("")  # ledger lost
    r = analyze_env(cfg, "overcooked", run_dir, forge, dry_run=False, out_dir=tmp_path / "public")
    assert all(a["cost"]["total"] is None for a in r["arms"])
    assert r["economics"]["break_even"]["status"] == "unavailable"
    assert any("no calls" in w for w in r["warnings"])
