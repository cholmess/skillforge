"""Demand-forecasting environment: implements the Environment protocol.

The policy (`Policy(problem).forecast()`) runs in the sandbox on one dataset (40 products x 5
stores x 730 days) and returns the expected demand for the next 28 days. The parent scores the
forecast against 10 random futures: WAPE per future, then
    score = mean over futures of clip(1 - (WAPE - WAPE_ref) / max(WAPE_naive - WAPE_ref, eps)).
Wrong shape, NaN/inf, crash or timeout => invalid, score 0; `evaluate` never raises.
"""

from __future__ import annotations

import inspect
from typing import Any

import numpy as np

from skillforge.config import Config
from skillforge.envs.base import EvalResult, Instance
from skillforge.envs.forecast import api, generator, reference
from skillforge.prereg import practice_seeds
from skillforge.sandbox import SandboxLimits, check_policy_code, run_policy

DRIVER = "skillforge.envs.forecast.driver:run_forecast"
VALIDATOR_DRIVER = "skillforge.envs.forecast.driver:run_validators"
API_MODULE = "skillforge.envs.forecast.api"
FUTURES = 10
VALIDATOR_TIMEOUT_S = 30


class ForecastEnv:
    name = "forecast"
    api_module = API_MODULE

    def __init__(self, cfg: Config, reference_cache_dir=None):
        self.cfg = cfg
        self.ec = cfg.experiment.envs.forecast
        self.ref_cache = reference_cache_dir or (cfg.runs_dir / "cache" / "forecast_ref")
        self._practice: list[Instance] | None = None

    # ------------------------------------------------------------------ instances

    def practice_instances(self) -> list[Instance]:
        if self._practice is None:
            self._practice = [self._instance(f"fc-practice-{i:02d}", "practice", generator.generate(s, "practice"))
                              for i, s in enumerate(practice_seeds(self.cfg, self.name))]
        return list(self._practice)

    def test_instances(self, test_seeds: list[int]) -> list[Instance]:
        # Shifted regime; params are latent parameters and never contain the seed.
        return [self._instance(f"fc-test-{i:02d}", "test", generator.generate(s, "test"))
                for i, s in enumerate(test_seeds)]

    def _instance(self, iid: str, split: str, params: dict[str, Any]) -> Instance:
        return Instance(env=self.name, instance_id=iid, split=split, params=params)

    # ------------------------------------------------------------------ text for solvers

    def task_spec(self, inst: Instance) -> str:
        p = inst.params
        return (
            "# Task: demand forecasting with censored sales\n\n"
            f"Write a Python `Policy` that forecasts the daily demand of {p['n_products']} products in "
            f"{p['n_stores']} stores for the next {p['horizon']} days, from {p['history_days']} days of "
            "history (sales, prices, promotions, store calendar). It is scored on the real demand "
            "of those days (WAPE), against a seasonal-naive baseline and a strong reference.\n\n"
            "## Things to know\n"
            "- Sales are not demand: when a shelf is empty, sales stop while demand continues.\n"
            "- Some columns may not mean what they seem, or may not exist in the future you are forecasting.\n"
            "- Some products are new and have a short history.\n"
            "- The price list, the promotion calendar and the store calendar of the forecast days are "
            "announced and may differ from the past.\n"
            "- Your model is also evaluated on other datasets and conditions it has not seen, so do not "
            "hard-code product or store ids; learn from the arrays in `Problem`. Check your model on a "
            "held-out *recent* period, not on random days."
        )

    def api_docs(self) -> str:
        return api.API_DOCS

    def dry_run_policy_code(self) -> str:
        from skillforge.envs.forecast import reference_policy

        return inspect.getsource(reference_policy)

    # ------------------------------------------------------------------ evaluation

    def evaluate(self, policy_code: str, inst: Instance, seed: int, record: bool = True) -> EvalResult:
        seeds = [generator.derive_seed("eval", seed, k) for k in range(FUTURES)]
        return self._run(policy_code, inst, seeds)

    def dev_evaluate(self, policy_code: str, inst: Instance) -> EvalResult:
        seeds = [generator.derive_seed("dev", inst.instance_id, k) for k in range(FUTURES)]
        return self._run(policy_code, inst, seeds)

    def limits(self) -> SandboxLimits:
        sb = self.cfg.experiment.sandbox
        return SandboxLimits(timeout_s=sb.timeout_s, memory_mb=sb.memory_mb,
                             allowed_imports=list(sb.allowed_imports), extra_allowed_modules=[API_MODULE])

    def _run(self, code: str, inst: Instance, seeds: list[int]) -> EvalResult:
        params = inst.params
        r = run_policy(code, DRIVER, {"params": params}, self.limits())
        diag = {"elapsed_s": r.elapsed_s, "peak_rss_mb": r.peak_rss_mb}
        if not r.ok:
            return EvalResult.invalid(r.error or "sandbox failure", r.error_kind, **diag)
        return self.score_output(params, r.result or {}, seeds, diag)

    def score_output(self, params: dict[str, Any], out: dict[str, Any], seeds: list[int],
                     diag: dict[str, Any] | None = None) -> EvalResult:
        diag = diag or {}
        try:
            fc = np.asarray(out.get("forecast"), dtype=float)
        except (TypeError, ValueError):
            return EvalResult.invalid("forecast is not a numeric array", "bad_output", **diag)
        shape = (params["n_products"], params["n_stores"], params["horizon"])
        if fc.shape != shape:
            return EvalResult.invalid(f"forecast has shape {fc.shape}, expected {shape}", "bad_output", **diag)
        if not np.isfinite(fc).all():
            return EvalResult.invalid("forecast contains NaN or infinite values", "bad_output", **diag)
        fc = np.maximum(fc, 0.0)

        real = generator.realize(params)
        refs = reference.references(params, self.ref_cache, real)
        scores, wapes, w_refs, w_naives = [], [], [], []
        masks = self._slices(params, real)
        acc = {k: np.zeros(4) for k in masks}   # abs err, forecast, demand, reference abs err
        for s in seeds:
            d = generator.future_demand(params, real, s)
            w, wr, wn = (reference.wape(f, d) for f in (fc, refs["ref"], refs["naive"]))
            wapes.append(w); w_refs.append(wr); w_naives.append(wn)
            scores.append(reference.score(w, wr, wn))
            for k, m in masks.items():
                acc[k] += [np.abs(fc - d)[m].sum(), fc[m].sum(), d[m].sum(), np.abs(refs["ref"] - d)[m].sum()]
        # Where the error is: WAPE and bias (forecast / demand - 1) per slice, next to the reference.
        slices = {}
        for k, (ae, f, d, rae) in acc.items():
            if d > 0:
                slices[k] = {"wape": round(float(ae / d), 4), "bias": round(float(f / d - 1), 4),
                             "wape_ref": round(float(rae / d), 4),
                             "demand_share": round(float(d / acc["all"][2]), 4)}
            elif masks[k].any():   # no demand at all (closed store): any forecast is pure error
                slices[k] = {"mean_forecast_per_cell": round(float(f / (len(seeds) * masks[k].sum())), 4),
                             "demand": 0.0}
        declared = out.get("declared_wape")
        w_mean = float(np.mean(wapes))
        metrics = {
            "wape": w_mean, "wape_ref": float(np.mean(w_refs)), "wape_naive": float(np.mean(w_naives)),
            "future_scores": scores, "slices": slices, "declared_wape": declared,
            "declared_gap": (w_mean - declared) if isinstance(declared, (int, float)) else None,
            **diag,
        }
        return EvalResult(score=float(np.mean(scores)), valid=True, metrics=metrics)

    @staticmethod
    def _slices(params: dict[str, Any], real: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
        """Boolean (P, S, H) masks of the forecast cells that each planted difficulty touches."""
        T, shape = params["history_days"], (params["n_products"], params["n_stores"], params["horizon"])
        prod = lambda v: np.broadcast_to(np.asarray(v, dtype=bool)[:, None, None], shape)  # noqa: E731
        day = lambda v: np.broadcast_to(np.asarray(v, dtype=bool)[:, None, T:], shape)     # noqa: E731
        so_rate = real["stockout"].mean(axis=(1, 2))
        since = real["since_promo"]
        return {
            "all": np.ones(shape, dtype=bool),
            "often_out_of_stock_products": prod(so_rate > 0.25),
            "rarely_out_of_stock_products": prod(so_rate <= 0.25),
            "new_products": prod(np.asarray(params["launch"]) >= T - 30),
            "promo_days": real["promo"][:, :, T:] > 0,
            "days_after_promo": day((since >= 1) & (since <= generator.DIP_DAYS)),
            "price_increased_products": prod(np.asarray(params["price_hike"]) > 0),
            "closed_store_days": np.broadcast_to(real["is_open"][None, :, T:] == 0, shape),
        }

    def run_validators(self, policy_code: str, inst: Instance, validators_code: str) -> list[str]:
        lim = self.limits()
        chk = check_policy_code(validators_code, lim.allowed_imports, lim.extra_allowed_modules, required_class=None)
        if not chk.ok:
            return ["validators: rejected: " + "; ".join(chk.errors)]
        lim.timeout_s = VALIDATOR_TIMEOUT_S
        r = run_policy(policy_code, VALIDATOR_DRIVER,
                       {"validators": validators_code, "params": inst.params,
                        "allowed_imports": lim.allowed_imports, "extra_allowed_modules": lim.extra_allowed_modules},
                       lim)
        if not r.ok:
            return [f"validators: policy could not be loaded ({r.error_kind}): {(r.error or '')[-500:]}"]
        if "error" in r.result:
            return ["validators: check() failed: " + r.result["error"][-800:]]
        return r.result["messages"]
