"""scripts/aggregate.py: shared-config comparison, the hackathon-table row, pack -> build."""

from __future__ import annotations

import importlib.util
import json

import pytest

from skillforge import REPO_ROOT

_spec = importlib.util.spec_from_file_location("aggregate", REPO_ROOT / "scripts" / "aggregate.py")
agg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agg)


def _raw(**shared):
    ex = {"teacher_model": "T", "max_tool_calls": 3, "sandbox": {"timeout_s": 60},
          "forge": {"round_instances": {"x": [0]}, "validation_instances": {"x": [0]}, "max_attempts": 3},
          "envs": {"x": {"correct_threshold": 0.5}}}
    ex.update(shared)
    return {"experiment": ex, "runtime": {"max_usd": 5}}


def test_per_env_entries_and_runtime_do_not_count_as_differences():
    a, b = _raw(), _raw()
    b["experiment"]["envs"] = {"y": {"correct_threshold": 0.9}}
    b["experiment"]["forge"]["round_instances"] = {"y": [1, 2]}
    b["runtime"]["max_usd"] = 25
    assert agg.compare_shared({"a": a, "b": b}) == []


def test_shared_difference_is_reported_with_both_values():
    b = _raw(max_tool_calls=4)
    b["experiment"]["sandbox"]["timeout_s"] = 30
    del b["experiment"]["teacher_model"]
    diffs = agg.compare_shared({"a": _raw(), "b": b})
    assert len(diffs) == 3
    assert any("max_tool_calls" in d and "a = 3" in d and "b = 4" in d for d in diffs)
    assert any("sandbox.timeout_s" in d for d in diffs)
    assert any("teacher_model" in d and agg.MISSING in d for d in diffs)


def _res(c1_cost, d_cost):
    return {"env": "x", "economics": {"c1_label": "C1@v3", "break_even": {"status": "unavailable"}},
            "arms": [{"label": "C1@v3", "snapshot": 3, "cost": c1_cost}, {"label": "D", "snapshot": None, "cost": d_cost}]}


def _cost(total, correct, n=5):
    return {"n": n, "correct": correct, "total": total,
            "per_correct": total / correct if total is not None and correct else None}


Q_OK = {"ratio": 0.95, "ci": [0.92, 0.99]}


def test_criterion_met_needs_both_quality_and_cost():
    r = agg.headline(_res(_cost(1.0, 5), _cost(10.0, 5)), Q_OK, {})
    assert r["met"] is True and r["reason"] is None and r["cost_ratio"] == pytest.approx(0.1)
    assert agg.headline(_res(_cost(4.0, 5), _cost(10.0, 5)), Q_OK, {})["met"] is False  # 40% of D's cost
    low = {"ratio": 0.80, "ci": [0.7, 0.9]}
    assert agg.headline(_res(_cost(1.0, 5), _cost(10.0, 5)), low, {})["met"] is False


def test_met_on_point_estimate_says_so_when_ci_reaches_below_the_bar():
    r = agg.headline(_res(_cost(1.0, 5), _cost(10.0, 5)), {"ratio": 0.95, "ci": [0.7, 1.2]}, {})
    assert r["met"] is True and "point estimate" in r["reason"]


def test_missing_inputs_are_undetermined_never_guessed():
    assert agg.headline(_res(_cost(None, 5), _cost(None, 5)), Q_OK, {})["met"] is None      # no prices
    assert agg.headline(_res(_cost(1.0, 5), _cost(10.0, 0)), Q_OK, {})["met"] is None       # D never correct
    assert agg.headline(_res(_cost(1.0, 5), _cost(10.0, 5)), {"ratio": None, "ci": [None, None]}, {})["met"] is None
    assert agg.headline(_res(_cost(1.0, 0), _cost(10.0, 5)), Q_OK, {})["met"] is False      # C1 never correct


def test_quality_ratio_is_paired_by_instance():
    rows = [{"label": lab, "instance_id": f"i{k}", "score": s * (k + 1), "infra_error": False}
            for k in range(6) for lab, s in (("C1@v3", 0.9), ("D", 1.0))]
    q = agg.quality_ratio(rows, "C1@v3")
    assert q["ratio"] == pytest.approx(0.9) and q["ci"] == pytest.approx([0.9, 0.9])


def test_solve_seconds_sums_calls_per_solve_then_averages():
    def rec(arm, snap, iid, lat, role="student", **ex):
        return {"role": role, "arm": arm, "instance_id": iid, "latency_s": lat, "extra": {"snapshot": snap, "repeat": 0, **ex}}
    led = [rec("C1", 3, "i0", 2.0), rec("C1", 3, "i0", 4.0), rec("C1", 3, "i1", 10.0),
           rec("D", None, "i0", 30.0, role="competitor"), rec("C1", 3, "i0", 99.0, kind="count_tokens"),
           rec(None, None, None, 50.0, role="mentor")]
    assert agg.solve_seconds(led) == {("C1", 3): pytest.approx(8.0), ("D", None): pytest.approx(30.0)}


async def test_pack_then_build_on_a_dry_run(cfg, tmp_path, monkeypatch):
    """A dry-run test run packs into a bundle and builds into a summary flagged as a dry run."""
    from skillforge.harness.run_test import run_test

    cfg.experiment.envs.jobshop.correct_threshold = 0.3
    await run_test(cfg, "jobshop", dry_run=True, arms=["A", "C1", "D"])
    cfg_file = tmp_path / "config.jobshop.yaml"
    cfg_file.write_text(json.dumps(cfg.model_dump(mode="json")))  # JSON is YAML
    monkeypatch.setenv("SKILLFORGE_CONFIG", str(cfg_file))

    res, summary, web = tmp_path / "results", tmp_path / "summary.md", tmp_path / "web"
    assert agg.main(["pack", "--env", "jobshop", "--dry-run", "--results-dir", str(res)]) == 0
    bundle = json.loads((res / "jobshop" / "bundle.json").read_text())
    assert bundle["dry_run"] and bundle["ledger_calls"][bundle["test_run_id"]] > 0
    assert agg.main(["build", "--dry-run", "--results-dir", str(res), "--summary", str(summary),
                     "--web-out", str(web)]) == 0
    text = summary.read_text()
    assert "DRY RUN" in text and "| jobshop | " in text and "analysis failed" not in text and "| invoices | not delivered" in text
    assert "superior" not in text
    out = json.loads((web / "results.json").read_text())
    assert out["dry_run"] and set(out["envs"]) == {"jobshop"} and "jobshop" in out["headline"]
    # A dry bundle is never mixed into a real build.
    assert agg.main(["build", "--results-dir", str(res), "--summary", str(summary), "--web-out", str(web)]) == 1
