# Forecasting demand from censored sales: course v1

## Mental model
You forecast the expected **demand** per (product, store, day) for 28 future days. Score is WAPE relative to a seasonal-naive forecast (score 0) and a strong reference (score 1). The naive baseline copies the last 4 weeks of *sales*. You beat it by fixing what it gets wrong:

1. **Sales ≤ demand.** On stockout days, sales are cut off (often 0 or unusually low). Averaging raw sales under-forecasts. You must detect censored days and correct for them.
2. **The future is different from the past.** Future prices, promotions and open/closed days are *given* and may be unlike the last 4 weeks (new price levels, a different promo calendar, new closing days). The model must respond to them through learned effects, not through memory.
3. **Noise.** Daily counts per series are noisy (Poisson-like). A 4-week average per series is a noisy level estimate. Pooling over 2 years, across stores and across products of a category, gives much better estimates.

The winning shape is a **multiplicative (log-linear) model** fitted on all history with shrinkage:

`demand[p,s,d] ≈ level[p,s] × weekday(d) × season(doy) × exp(elasticity·log(price/ref_price)) × promo_lift × trend`

- Fit it as a Poisson regression (Newton/IRLS steps with ridge) on uncensored-or-imputed data.
- Predict for future days from the announced price, promo and calendar.
- Multiply by `is_open`.

In my runs this structure scored 0.88–1.00. What separated the low from the high scores was the quality of censoring handling and the richness of the shrunk effects, not exotic modelling.

## Key concepts

**Valid training cell.** `valid = isfinite(sales) & store open that day & price finite > 0`.
- NaN (product not launched yet) and closed days are *not* zero-demand observations. Exclude them from the fit (weight 0). Never `nan_to_num` them into the target.

**Stockout detection: use two complementary signals.**
- *Inventory reconstruction*: `inv = cumsum(restock − sales) + inv0`, with `inv0` chosen so the minimum is 0. Days where reconstructed end-of-day stock ≈ 0 are censored. See `snippets/stockout_mask.py`. Sanity-check the flagged fraction: plausible is a few % to ~30%. If `restock_qty` is all zero/NaN, or flags exceed ~60% of days, distrust it and fall back to the statistical signal.
- *Statistical*: after a first model fit, a run of consecutive zero-sales valid days whose summed expected demand exceeds ~6–10 is essentially impossible by chance (P ≈ exp(−sum)). Flag the whole run, and the day before it as partially censored. Redo this once or twice during fitting as the model improves.
- `restock_qty` is history-only (NaN in the future). Use it only for detection, never as a feature.

**Censoring correction (EM style).** On a censored day you know demand ≥ sales.
- Replace the target with `E[D | D ≥ sales]` under the current model mean (`snippets/cond_mean.py`), refit, and repeat for several iterations.
- This is better than dropping the days. It is also better than `max(sales, mu)`, which my weakest run used.
- Start imputing only after 1–2 iterations on the raw data, so `mu` is sensible first.

**Pooling and shrinkage hierarchy.**
- Global and per-category effects for weekday, yearly harmonics (2–3 sin/cos pairs of `doy`/365.25), price, promo and trend.
- On top of that, a store×weekday effect (strongly shrunk).
- Per-product *deviations* for price elasticity, promo lift and trend, with a strong ridge towards the category value.
- Per-series level (product×store), lightly shrunk towards the category.
- Loosening the ridge on per-product effects made my score **worse**. When unsure, shrink harder.

**Price as relative log-price.**
- Feature = `log(price / ref)`. `ref` is the product's median historical price, preferably on non-promo days. Clip to about ±1.5.
- Price and promo are strongly correlated (promos come with discounts), so include *both* and regularize. A small prior on elasticity (around −1) helps.
- Log-linear elasticity extrapolates reasonably to future prices outside the historical range. A per-price-level lookup does not.

**Promo dynamics.** Promo lifts sales (≈2× in my data). The days right after a promo can dip (≈0.8×). Features "1, 2, 3, 4–7 days since the last promo day" capture this and were part of my best run.

**New products.**
- Their history starts late (leading NaNs). The level comes from the few valid days plus category pooling.
- Seasonality, weekday and elasticity come from the category.
- Launch-age effects (`exp(-age/τ)` features for new products only, shared coefficients) absorb launch spikes so the level is not biased.
- Shrink their trend extra hard.
- If a series has zero valid days, fill its level from the category/store median.

**Recent-level adjustment.**
- After the fit, compare imputed actuals with model means over the last 4–16 weeks per series: `ratio = (sum_y + k) / (sum_mu + k)`, clipped (e.g. 0.5–2). See `snippets/recent_ratio.py`.
- Whether it helps depends on the dataset. Decide with the holdout between no adjustment and a few windows/strengths. Keep it only if it clearly wins.

**Holdout = the last 28 days.**
- Fit on days `< T−28`, forecast `T−28..T−1` using the *known* price/promo/open of those days, and compute WAPE against sales on valid, **non-censored** cells only (`snippets/holdout_wape.py`).
- Use it to pick a handful of options, then refit on all T days for the real forecast.
- Set `self.validation_wape`.

## Decision principles
1. **Demand, not sales.** Every average, level or ratio must be computed on imputed targets or with censored days excluded. If your mean forecast is not somewhat above mean recent sales on a dataset with stockouts, something is wrong.
2. **Everything the future needs must come from future-known arrays**: `price`, `promo`, `is_open`, `dow`, `doy`, `category`. Never from future `restock_qty` or lagged sales.
3. **Closed day → forecast exactly 0.** Use the *future* `is_open`, not the historical weekday pattern. An open day gets a full-model forecast, even if that weekday used to be closed.
4. **Multiplicative effects, fitted jointly.** Estimating the weekday profile, then promo, then price separately lets confounding (promo↔price, stockouts↔promos) leak in. One regularized Poisson regression handles it.
5. **Shrink towards the pool.** Category first, product deviations second. Use small ridges on well-identified global terms and big ridges on per-product slopes and store×weekday.
6. **Forecast the expected value.** No sampling, no rounding, no deliberate under- or over-shooting.
7. **Stay generic.** Derive the number of categories, weekdays, P, S, T and H from the arrays (`H = price.shape[2] − sales.shape[2]`). Remap categories with `np.unique(..., return_inverse=True)`. Never hard-code ids.
8. **Robustness.**
   - Clip the linear predictor before `exp` (e.g. −10..12).
   - Cap Newton step sizes.
   - Finish with `nan_to_num`, `maximum(0)` and a shape check.
   - Wrap the whole model in try/except with a simple fallback (recent mean sales × future `is_open`), so that a bug never yields an invalid run.
9. **Time budget 60 s.** You fit at least twice (holdout + full). Keep the design matrix compact (float32, per-product blocks or sparse-by-construction index tricks) and Newton iterations to ~10–20. Do not grid-search many models.
10. **Build incrementally.** First get a valid pooled multiplicative model with open-masking. Then add censoring. Then per-product shrunk slopes. Then post-promo/age features and the ratio choice. Each step should improve the holdout and the run_dev score.

## Common mistakes
- **Treating zeros as demand.** Closed days, pre-launch NaNs and stockout zeros in the target drag levels down. *Detect*: forecast mean ≤ recent sales mean; low level on products with long zero runs. *Fix*: valid mask + censor flags + imputation.
- **Dropping censored days instead of imputing**, or imputing with `max(sales, mu)`. Both are biased low, because stockouts happen on high-demand days. *Fix*: the conditional mean `E[D | D ≥ s]`, iterated.
- **Trusting inventory reconstruction blindly.** The initial stock is unknown, and the column may be absent or meaningless. *Detect*: the flagged fraction is 0 or huge. *Fix*: a fallback/complement with the zero-run test.
- **Flagging true low-demand series as stockouts.** A slow seller has many honest zeros. *Fix*: require the summed expected demand over the zero run to exceed a threshold, not just the run length.
- **Seasonal-naive thinking.** Using only the last weeks ignores future price changes, promo calendar changes and yearly seasonality. *Detect*: the forecast is unchanged when future prices change (the validator tests this).
- **Promo/price confounding.** Fitting only promo, or only price, mis-predicts a future where the discount depth or promo frequency differs. Include both.
- **Per-series or per-product parameters with weak regularization.** Noisy elasticities blow up when future prices move. *Detect*: a handful of series with absurd forecasts. *Fix*: stronger ridge to the category, clip log-price, cap the forecast at a multiple of the historical maximum.
- **Holdout on raw sales including censored days.** This rewards under-forecasting and picks the wrong options. Mask the censored cells using flags from the full fit.
- **Random-day validation.** It leaks the level and trend. Always validate on the last block.
- **Over-reacting to the recent ratio.** An unshrunk or unclipped ratio follows noise and unimputed stockouts. Shrink it with pseudo-counts and choose it by holdout.
- **Trend extrapolation.** A linear log-trend over 2 years is fine only with a ridge. For new products it explodes, so shrink it much harder.
- **Wasting run_dev calls on crashes.** My traces had crashed runs. Check shapes mentally, guard `np.linalg.solve` with a try and an lstsq fallback, and keep the outer fallback.

## Self-check
Before submitting, confirm with run_dev (and the validator messages):
1. Valid run: shape `(P, S, H)`, finite, non-negative, well under 60 s.
2. The forecast is exactly 0 where future `is_open == 0`, and positive on open days.
3. The mean forecast on open days is in a plausible range versus recent mean sales. Typically it is 1.0–1.6×, higher when stockouts were frequent or when the future has more promos or lower prices.
4. `self.validation_wape` is set, and the holdout WAPE of your model is clearly below a seasonal-naive forecast on the same masked cells.
5. The flagged censoring fraction is sane (not 0% when there are long zero runs, not > 50%).
6. Raising all future prices lowers the forecast. Adding future promos raises it.
7. New products (leading NaNs) get forecasts comparable to their recent valid sales and to their category peers, not 0 and not huge.
8. Each added component improved the score. If a change lowers the run_dev score, revert it. I did, when looser regularisation hurt.
