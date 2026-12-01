# Forecasting demand from censored sales: course v2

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

This structure scores 0.6–1.0 depending on how complete it is. A **working** simple version (0.6–0.8) is worth far more than a richer version that crashes: a crash, or a fallback to recent means, scores about 0. So get a working version first, then extend it one step at a time.

## Key concepts

**Valid training cell.** `valid = isfinite(sales) & store open that day & price finite > 0`.
- NaN (product not launched yet) and closed days are *not* zero-demand observations. Exclude them from the fit (weight 0). Never `nan_to_num` them into the target.

**Stockout detection: use two complementary signals.**
- *Inventory reconstruction*: `inv = cumsum(restock − sales) + inv0`, with `inv0` chosen so the minimum is 0. Days where reconstructed end-of-day stock ≈ 0 are censored. See `snippets/stockout_mask.py`. Sanity-check the flagged fraction: plausible is a few % to ~30%. If `restock_qty` is all zero/NaN, or flags exceed ~60% of days, distrust it and fall back to the statistical signal.
- *Statistical*: after a first model fit, a run of consecutive zero-sales valid days whose summed expected demand exceeds ~6–10 is essentially impossible by chance. Flag the whole run. Redo this once or twice during fitting as the model improves.
- `restock_qty` is history-only (NaN in the future). Use it only for detection, never as a feature.

**Censoring correction (EM style).** On a censored day you know demand ≥ sales.
- Replace the target with `E[D | D ≥ sales]` under the current model mean (`snippets/cond_mean.py`), refit, and repeat for several iterations.
- This is better than dropping the days and better than `max(sales, mu)`.
- Apply it to zero-sales censored days as well (there it returns about `mu`), instead of giving them weight 0.
- Start imputing only after 1–2 iterations on the raw data, so `mu` is sensible first.

**Pooling and shrinkage hierarchy.**
- Global and **per-category** effects for weekday and yearly harmonics (2–3 sin/cos pairs of `doy`/365.25). Global price, promo and trend effects.
- On top of that, a store×weekday effect (strongly shrunk).
- Per-product *deviations* for price elasticity, promo lift and trend, with a strong ridge towards the shared value (≈20 for price and promo, ≈100 for trend).
- Per-series level (product×store), lightly shrunk towards the category.
- Loosening the ridge on per-product effects made scores **worse**. When unsure, shrink harder.

**Price as relative log-price.**
- Feature = `log(price / ref)`. `ref` is the product's median historical price, preferably on non-promo days. Clip to about ±1.5.
- Price and promo are strongly correlated, so include *both* and regularize. A small prior on elasticity (around −1) helps.
- Log-linear elasticity extrapolates reasonably to future prices outside the historical range.

**Promo dynamics.** Promo lifts sales. The days right after a promo can dip. Features "1, 2, 3, 4–7 days since the last promo day" capture this.

**New products.**
- Their history starts late (leading NaNs). The level comes from the few valid days plus category pooling.
- Seasonality, weekday and elasticity come from the category.
- A launch-age feature (`exp(-age/14)` for late-starting series only, shared coefficient) absorbs launch spikes.
- Shrink their trend extra hard.
- If a series has zero valid days, fill its level from the category.

**Recent-level adjustment.**
- `ratio = (sum_y + k) / (sum_mu + k)` over the last 4–16 weeks, clipped (`snippets/recent_ratio.py`).
- Keep it only if the holdout clearly says it helps.

**Holdout = the last 28 days.**
- Fit on days `< T−28`, forecast `T−28..T−1` using the *known* price/promo/open of those days, and compute WAPE on valid, **non-censored** cells only (`snippets/holdout_wape.py`).
- Set `self.validation_wape`.

## Decision principles
1. **Demand, not sales.** Every average, level or ratio must be computed on imputed targets or with censored days excluded.
2. **Everything the future needs must come from future-known arrays**: `price`, `promo`, `is_open`, `dow`, `doy`, `category`.
3. **Closed day → forecast exactly 0.** Use the *future* `is_open`. An open day gets a full-model forecast, even if that weekday used to be closed.
4. **Multiplicative effects, fitted jointly.** One regularized Poisson regression handles confounding.
5. **Shrink towards the pool.** Category first, product deviations second.
6. **Forecast the expected value.** No sampling and no rounding.
7. **Stay generic.** Derive P, S, T, H and the number of categories and weekdays from the arrays. Remap categories with `np.unique(..., return_inverse=True)`.
8. **Robustness.**
   - Clip the linear predictor before `exp` (−10..12).
   - Cap Newton step sizes.
   - Guard `np.linalg.solve` with an lstsq fallback.
   - Finish with `nan_to_num`, `maximum(0)` and a shape check.
   - Wrap the model in try/except with a simple fallback (recent mean sales × future `is_open`), and **record why it fired** so the validator can show it:
   ```python
   except Exception as e:
       self.fallback_reason = repr(e)   # validator prints this
       f = self._fallback()
   ```
9. **Time budget.** The hard limit is 60 s, but the validator runs your policy twice within 30 s, so aim for ≲10 s per run. You fit twice (holdout + full). Keep the design compact and Newton iterations to ~10–20. Do not grid-search.
10. **Build incrementally and never submit unrun code.**
    - Run 1 is a model you are confident will run: pooled multiplicative model, open-masking, censoring, shrunk per-product slopes.
    - Each later run adds ONE small thing to the working code.
    - Submit, character for character, the best-scoring version that run_dev actually executed.

## Common mistakes
- **Submitting code that was never run**, or a "final improvement" made after the last run_dev. If it crashes or falls back, the score is 0. Submit the best *run* version.
- **Rewriting instead of extending.** Replacing a working fitter with a new one (a different optimizer or a new parameter layout) to add effects is a rewrite, and rewrites break. Add columns/terms to the code that already works.
- **Silent fallback.** The main model crashes inside try/except and the naive fallback is scored (≈0–0.4). *Detect*: the validator says "FALLBACK ACTIVE", or "forecast is flat", or "does not fall when prices rise". *Fix*: read the reason and fix that bug first.
- **Mixing history-length (T) and full-length (T+H) arrays.** Sales, restock and censor flags have T days. Price, promo, open, dow and doy have T+H. *Fix*: suffix names (`valid_T`, `lp_D`), pad once, and prefer slicing long arrays down.
- **Treating zeros as demand.** Closed days, pre-launch NaNs and stockout zeros in the target drag levels down.
- **Dropping censored days instead of imputing**, or imputing with `max(sales, mu)`.
- **Trusting inventory reconstruction blindly**, or flagging honest zeros of slow sellers. Require the summed expected demand over the zero run to exceed a threshold.
- **Seasonal-naive thinking.** The forecast is unchanged when future prices change (the validator tests this).
- **Promo/price confounding.** Include both.
- **Weakly regularized per-product parameters.** Use a stronger ridge, clip log-price, and cap the forecast at ~3× the historical maximum.
- **Holdout on raw sales including censored days**, or random-day validation.
- **Over-reacting to the recent ratio.** Shrink it and choose it by holdout.
- **Trend extrapolation** without a ridge, especially for new products.

## Self-check
Before submitting, confirm with run_dev (and the validator messages):
1. Valid run: shape `(P, S, H)`, finite, non-negative, fast enough that the validator did not time out.
2. No "FALLBACK ACTIVE", "flat" or "does not fall when prices rise" message.
3. The forecast is exactly 0 where future `is_open == 0`, and positive on open days.
4. The mean forecast on open days is typically 1.0–1.6× recent mean sales.
5. `self.validation_wape` is set from a real last-28-days holdout.
6. Raising future prices lowers the forecast.
7. New products get forecasts comparable to their recent valid sales and their category peers.
8. **The code you submit is identical to the code of your best run_dev run.** If the last run scored lower than an earlier one, or crashed, submit the earlier code.

## Tips
1. **Never submit unrun or regressed code (most important).**
   - *Observed*: after an earlier version of this course urged richer models, students who previously scored 0.76 and 0.83 submitted versions that scored 0.00.
   - *Why*: the student attempted too large a change at once and submitted without a clean run of that exact code.
   - *Do*: keep a copy of the best-scoring code. Submit it unchanged unless a later run_dev run of the new code scored higher, with no validator warnings. The one exception: if *no* run ever executed your main model (all were fallback or crash), submit the minimal bug fix.
2. **Improve by small additions, not by rewrites.**
   - *Observed*: the first valid versions scored 0.62–0.83 with a dense Newton/IRLS fit.
   - *Why this matters*: those fitters work, and the gains come from extra terms, not from a new algorithm.
   - *Do*: with remaining run_dev calls, add one item per run to the existing design, each with its ridge. Order:
     - (a) per-category seasonal harmonics and category×weekday columns (ridge ≈ 1);
     - (b) per-product trend deviation (ridge ≈ 100) and a launch-age column;
     - (c) imputing zero-sales censored days instead of weight 0.

     If a run scores lower, revert.
3. **A hidden crash scored as "the model".**
   - *Observed*: one student got 0.41 twice with "forecast does not fall when future prices rise". The model had raised a shape error inside try/except, so the fallback was being scored.
   - *Why*: the except swallowed the error.
   - *Do*: set `self.fallback_reason = repr(e)` in the except. A score < 0.5 with that validator message means "crashed", not "weak model". Fix the crash before changing anything else.
4. **T versus T+H shape bugs.**
   - *Observed*: a mask was padded to full length twice (758 versus 786 days).
   - *Why*: history-length and full-length arrays had similar names.
   - *Do*: suffix arrays with their time length, pad once, and check `.shape` right after building each.
5. **Global-only weekday and seasonality leave score on the table.**
   - *Observed*: the 0.62–0.83 models had one weekday profile and one seasonal curve for all products. The 1.00 model had them per category, plus per-product trend and launch-age.
   - *Do*: add these as in Tip 2, as extra columns in your working model, one run at a time.
6. **Censored zero-sales days were dropped.**
   - *Observed*: two students set weight 0 on stockout days with 0 sales.
   - *Why*: "there is no information on a zero day" seems intuitive.
   - *Do*: impute them with `cond_mean_ge(sales, mu)` like the other censored days.
7. **Validator timeout = no checks.**
   - *Observed*: one first run lost all validator feedback ("timed out after 30s").
   - *Why*: a wide dense matrix plus Python loops, fitted twice.
   - *Do*: aim for ≲10 s per policy run. Use float32, few Newton iterations, and `.tolist()` in per-day loops. Adding columns (Tip 2) must not push you past this. If it does, fit the per-category columns only and drop the less useful ones.
8. **Stopping after one run is fine only if the alternative is risk.**
   - *Observed*: students submitted after one run with calls left.
   - *Do*: use the spare calls for Tip 2 additions. Tip 1 guarantees you cannot end below your first score.
