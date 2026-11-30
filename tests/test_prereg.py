from __future__ import annotations

import json
import shutil

import pytest

from skillforge import REPO_ROOT
from skillforge.harness.run_test import check_preregistration
from skillforge.prereg import PreregError, freeze, load_test_seeds, practice_seeds, verify


@pytest.fixture
def repo(tmp_path, cfg):
    """A throwaway copy of the source tree, so tests can tamper with it."""
    root = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "skillforge", root / "skillforge", ignore=shutil.ignore_patterns("__pycache__"))
    cfg.experiment.envs.overcooked.correct_threshold = 0.5
    return root


def test_freeze_then_verify_ok(repo, cfg):
    out = freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    assert {p.name for p in out.iterdir()} == {"frozen.json", "test_seeds.json", "MANIFEST.sha256"}
    assert verify("overcooked", cfg, prereg_dir=repo / "prereg", root=repo) == []

    frozen = json.loads((out / "frozen.json").read_text())
    assert frozen["arms"] == ["A", "B_docs", "C0", "C1", "D"]
    assert frozen["max_tool_calls"] == cfg.experiment.max_tool_calls
    assert frozen["experiment"]["envs"]["overcooked"]["episode_seeds"] == 3
    assert "analysis_plan" in frozen and "code_hashes" in frozen
    assert "test_seeds" not in frozen  # seeds live only in test_seeds.json


def test_test_seeds_disjoint_from_practice(repo, cfg):
    out = freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    seeds = json.loads((out / "test_seeds.json").read_text())["test_seeds"]
    assert len(seeds) == cfg.experiment.envs.overcooked.n_test == len(set(seeds))
    assert not set(seeds) & set(practice_seeds(cfg, "overcooked"))


def test_refuses_without_correct_threshold(repo, cfg):
    cfg.experiment.envs.overcooked.correct_threshold = None
    with pytest.raises(PreregError, match="correct_threshold"):
        freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)


def test_refuses_to_overwrite(repo, cfg):
    freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    with pytest.raises(PreregError, match="already frozen"):
        freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)


def test_detects_code_change(repo, cfg):
    freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    f = repo / "skillforge" / "sandbox" / "runner.py"
    f.write_text(f.read_text() + "\n# tweak\n")
    problems = verify("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    assert any("skillforge/sandbox/runner.py changed" in p for p in problems)


def test_detects_added_file(repo, cfg):
    freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    (repo / "skillforge" / "harness" / "sneaky.py").write_text("x = 1\n")
    problems = verify("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    assert any("sneaky.py was added" in p for p in problems)


def test_detects_experiment_config_change(repo, cfg):
    freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    cfg.experiment.max_tool_calls += 1
    problems = verify("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    assert any("config.yaml#experiment changed" in p for p in problems)


def test_pricing_and_runtime_changes_are_allowed(repo, cfg):
    freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    cfg.runtime.max_usd = 999
    cfg.pricing["claude-haiku-5-5"].input = 123.0
    assert verify("overcooked", cfg, prereg_dir=repo / "prereg", root=repo) == []


def test_detects_tampered_seeds(repo, cfg):
    out = freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    (out / "test_seeds.json").write_text(json.dumps({"env": "overcooked", "test_seeds": [1, 2, 3]}))
    problems = verify("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    assert any("test_seeds.json was modified" in p for p in problems)


def test_unfrozen_env_fails_verify(repo, cfg):
    assert verify("jobshop", cfg, prereg_dir=repo / "prereg", root=repo)


def test_test_seeds_only_loadable_from_run_test(repo, cfg):
    out = freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    with pytest.raises(PreregError, match="only be loaded by"):
        load_test_seeds("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    seeds = check_preregistration("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    assert seeds == json.loads((out / "test_seeds.json").read_text())["test_seeds"]


def test_run_test_refuses_on_mismatch(repo, cfg):
    freeze("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)
    cfg.experiment.repeats = 99
    with pytest.raises(PreregError, match="preregistration check failed"):
        check_preregistration("overcooked", cfg, prereg_dir=repo / "prereg", root=repo)


def test_only_run_test_references_test_seeds():
    """Static isolation check: no other module may touch the seed loader or the seeds file."""
    offenders = []
    for f in (REPO_ROOT / "skillforge").rglob("*.py"):
        rel = f.relative_to(REPO_ROOT).as_posix()
        if rel in ("skillforge/prereg.py", "skillforge/harness/run_test.py"):
            continue
        text = f.read_text()
        if "load_test_seeds" in text or "test_seeds.json" in text:
            offenders.append(rel)
    assert offenders == []


def test_other_envs_config_does_not_affect_freeze(cfg):
    """Setting job-shop's threshold (for its own freeze) must not invalidate the Overcooked freeze."""
    from skillforge.prereg import code_hashes

    before = code_hashes("overcooked", cfg)["config.yaml#experiment"]
    cfg.experiment.envs.jobshop.correct_threshold = 0.5
    cfg.experiment.forge.round_instances["jobshop"] = [9]
    assert code_hashes("overcooked", cfg)["config.yaml#experiment"] == before
    cfg.experiment.envs.overcooked.horizon += 1
    assert code_hashes("overcooked", cfg)["config.yaml#experiment"] != before
    cfg.experiment.envs.overcooked.horizon -= 1
    cfg.experiment.max_tool_calls += 1  # shared setting: affects every env
    assert code_hashes("overcooked", cfg)["config.yaml#experiment"] != before


def _set_line_endings(root, crlf: bool) -> None:
    for f in root.rglob("*"):
        if f.is_file() and f.suffix in {".py", ".md", ".json", ".sha256"}:
            b = f.read_bytes().replace(b"\r\n", b"\n")
            f.write_bytes(b.replace(b"\n", b"\r\n") if crlf else b)


def test_freeze_on_windows_checkout_verifies_on_posix_checkout(repo, cfg):
    """git autocrlf gives a Windows clone CRLF files; the freeze must verify on any clone."""
    _set_line_endings(repo, crlf=True)
    cfg.experiment.envs.jobshop.correct_threshold = 0.5
    out = freeze("jobshop", cfg, prereg_dir=repo / "prereg", root=repo)
    manifest = (out / "MANIFEST.sha256").read_text()
    assert "\\" not in manifest and "skillforge/sandbox/runner.py" in manifest  # POSIX keys
    _set_line_endings(repo, crlf=False)  # the same commit, checked out on Linux/macOS
    _set_line_endings(repo / "prereg", crlf=False)
    assert verify("jobshop", cfg, prereg_dir=repo / "prereg", root=repo) == []
