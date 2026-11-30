from __future__ import annotations


import json

import numpy as np
import pytest

from skillforge.envs.forecast import api, driver, generator as gen, reference as ref, reference_policy
from skillforge.envs.forecast.env import ForecastEnv
from skillforge.sandbox import detect_backend

needs_os_sandbox = pytest.mark.skipif(detect_backend() == "none", reason="no OS-level sandbox")


@pytest.fixture
def env(cfg):
    return ForecastEnv(cfg)


@pytest.fixture(scope="module")
def practice():
    p = gen.generate(7, "practice")
    return p, gen.realize(p)


def test_generation_is_deterministic_and_hides_seed():
    a, b = gen.generate(123, "test"), gen.generate(123, "test")
    assert a == b and gen.generate(124, "test") != a
    assert not any(v == 123 for v in a.values() if isinstance(v, int))


def test_sales_are_censored_and_leak_column_is_future_nan(practice):
    p, real = practice
    obs = np.isfinite(real["sales"])
    assert real["stockout"][obs].mean() > 0.10                      # stockouts exist
    assert (real["sales"][obs] <= real["demand"][:, :, :gen.T][obs] + 1e-9).all()
    assert np.isnan(real["restock_qty"][:, :, gen.T:]).all()
    assert np.isfinite(real["restock_qty"][:, :, :gen.T]).all()


def test_cold_start_products_have_nan_history(practice):
    _, real = practice
    cold = np.isnan(real["sales"][:, :, gen.T - 31]).all(axis=1)       # launched in the last 30 days
    assert cold.sum() == round(gen.COLD_FRAC * gen.P)
    mid = np.isnan(real["sales"][:, :, 0]).all(axis=1) & ~cold          # launched mid-history
    assert mid.sum() == round(gen.MID_LAUNCH_FRAC * gen.P)
    assert np.isfinite(real["sales"][:, :, -1]).all()


def test_test_regime_shifts():
    p = gen.generate(7, "test")
    q = gen.generate(7, "practice")
    real = gen.realize(p)
    assert p["closed_store"] >= 0 and real["is_open"][p["closed_store"], gen.T + 7:].sum() == 0
    assert sum(h > 0 for h in p["price_hike"]) == round(0.40 * gen.P)
    assert not any(q["price_hike"]) and q["closed_store"] == -1
    assert real["stockout"][np.isfinite(real["sales"])].mean() > gen.realize(q)["stockout"].mean()


def test_reference_beats_naive_and_scores_are_ordered(practice, tmp_path):
    p, real = practice
    refs = ref.references(p, tmp_path, real)
    d = gen.future_demand(p, real, 1)
    w_ref, w_naive = ref.wape(refs["ref"], d), ref.wape(refs["naive"], d)
    assert w_ref < w_naive
    assert ref.score(w_ref, w_ref, w_naive) == 1.0 and ref.score(w_naive, w_ref, w_naive) == 0.0
    assert np.array_equal(ref.references(p, tmp_path)["ref"], refs["ref"])   # cache hit


def test_dry_run_policy_scores_between_naive_and_reference(env):
    inst = env.practice_instances()[0]
    out = driver.run_forecast(reference_policy, {"params": inst.params})
    res = env.score_output(inst.params, out, [1, 2, 3])
    assert res.valid and 0.0 < res.score <= 1.0
    assert res.metrics["wape_ref"] < res.metrics["wape"] < res.metrics["wape_naive"]


@pytest.mark.parametrize("bad", [np.zeros((3, 3, 3)).tolist(), "x", None])
def test_invalid_outputs_score_zero_and_never_raise(env, bad):
    inst = env.practice_instances()[0]
    res = env.score_output(inst.params, {"forecast": bad}, [1])
    assert not res.valid and res.score == 0.0


def test_nan_forecast_invalid_and_negative_clipped(env):
    inst = env.practice_instances()[0]
    shape = (gen.P, gen.S, gen.H)
    nan = np.full(shape, np.nan)
    assert not env.score_output(inst.params, {"forecast": nan.tolist()}, [1]).valid
    res = env.score_output(inst.params, {"forecast": np.full(shape, -5.0).tolist()}, [1])
    assert res.valid and res.score == 0.0


def test_declared_gap_reported(env):
    inst = env.practice_instances()[0]
    out = driver.run_forecast(reference_policy, {"params": inst.params})
    out["declared_wape"] = 0.1
    res = env.score_output(inst.params, out, [1])
    assert res.metrics["declared_gap"] == pytest.approx(res.metrics["wape"] - 0.1)


def test_spec_and_docs_do_not_contain_ground_truth_or_reference(env):
    inst = env.practice_instances()[0]
    text = env.task_spec(inst) + env.api_docs()
    for forbidden in ("noise_key", "stockout", "elasticity", "gradient boosting".replace("gradient boosting", "HistGradient")):
        assert forbidden not in text
    assert str(inst.params["noise_key"]) not in text
    # the leaking column is documented honestly as a delivery, without saying it is a trap
    assert "leak" not in text.lower()


def test_policy_module_only_needs_api_and_numpy():
    from skillforge.sandbox import check_policy_code
    import inspect

    chk = check_policy_code(inspect.getsource(reference_policy), ["numpy", "math"],
                            ["skillforge.envs.forecast.api"])
    assert chk.ok, chk.errors


def test_sandbox_driver_scale_fits_limits(practice):
    p, _ = practice
    prob = driver.problem_from_params(p)
    assert prob.sales.size == gen.P * gen.S * gen.T == 146_000
    assert isinstance(prob, api.Problem)


@needs_os_sandbox
def test_evaluate_in_sandbox(cfg):
    cfg.experiment.sandbox.allowed_imports = list(cfg.experiment.sandbox.allowed_imports)
    env = ForecastEnv(cfg)
    res = env.evaluate(env.dry_run_policy_code(), env.practice_instances()[0], seed=5)
    assert res.valid and 0 < res.score <= 1


def test_traps_bite_the_simple_policy_but_leave_headroom(env):
    """The level/weekday/promo heuristic must stay well below the reference on practice data."""
    scores = []
    for inst in env.practice_instances()[:3]:
        out = driver.run_forecast(reference_policy, {"params": inst.params})
        scores.append(env.score_output(inst.params, out, [1, 2, 3]).score)
    assert 0.05 < np.mean(scores) < 0.65


def test_slice_metrics_locate_the_error(cfg):
    env = ForecastEnv(cfg)
    inst = env.test_instances([11])[0]
    out = driver.run_forecast(reference_policy, {"params": inst.params})
    sl = env.score_output(inst.params, out, [1, 2]).metrics["slices"]
    assert {"all", "often_out_of_stock_products", "new_products", "promo_days", "days_after_promo",
            "price_increased_products", "closed_store_days"} <= set(sl)
    assert sl["often_out_of_stock_products"]["bias"] < 0          # censored sales understate demand
    assert sl["new_products"]["bias"] > 0                         # launch spike overstates it
    assert sl["closed_store_days"]["mean_forecast_per_cell"] == 0  # the policy honours is_open
    json.dumps(sl)


def test_reference_is_at_least_as_good_as_either_model(practice):
    p, real = practice
    mu = real["mu"][:, :, gen.T:]
    best = ref.references(p, None, real)["ref"]
    assert ref.wape(best, mu) <= min(ref.wape(ref.gb_forecast(real), mu),
                                     ref.wape(ref.structural_forecast(real), mu)) + 1e-12
