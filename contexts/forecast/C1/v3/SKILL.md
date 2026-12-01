# Forecasting demand from censored sales: course v3

## Mental model
You forecast the expected **demand** per (product, store, day) for 28 future days. Score is WAPE relative to a seasonal-naive forecast (score 0) and a strong reference (score 1). The naive baseline copies the last 4 weeks of *sales*. You beat it by fixing what it gets wrong:

1. **Sales ≤ demand.** On stockout days, sales are cut off (often 0 or unusually low). Averaging raw sales under-forecasts. You must detect censored days and correct for them.
2. **The future is different from the past.** Future prices, promotions and open/closed days are *given* and may be unlike the last 4 weeks. The model must respond to them through learned effects, not through memory.
3. **Noise.** Daily counts per series are noisy (Poisson-like). Pooling over 2 years, across stores and across products of a category, gives much better estimates than a 4-week average.

The winning shape is a **multiplicative (log-linear) model** fitted on all history with shrinkage:

`demand[p,s,d] ≈ level[p,s] × weekday(d) × season(doy) × exp(elasticity·log(price/ref_price)) × promo_lift × trend`

- Fit it as a Poisson regression (Newton/IRLS steps with ridge) on uncensored-or-imputed data.
- Predict for future days from the announced price, promo and calendar.
- Multiply by `is_open`.

Students who implemented the **complete component checklist** below on their first run scored 1.00. Students who left out one or two items scored 0.94–0.98. A crash or a silent fallback scores about 0. So: working first, complete second, and never trade a working version for an unrun one.

## Key concepts

**Valid training cell.** `valid = isfinite(sales) & store open that day & price finite > 0`.
- NaN (product not launched yet) and closed days are *not* zero-demand observations. Exclude them from the fit. Never `nan_to_num` them into the target.

**Stockout detection: use two complementary signals.**
- *Inventory reconstruction*: `inv = cumsum(restock − sales) + inv0`, with `inv0` chosen so the minimum is 0. Days where end-of-day stock ≈ 0 are censored. See `snippets/stockout_mask.py`. If `restock_qty` is all zero/NaN, or flags exceed ~60% of days, distrust it and rely on the statistical signal.
- *Statistical*: after a first fit, a run of consecutive zero-sales valid days whose **summed expected demand exceeds ~8** is essentially impossible by chance. Flag the whole run. The summed-mean threshold is the only condition needed: do not add a minimum run length, because a single zero day of a fast seller (mean 10) is just as impossible. Redo once or twice as the model improves.
- `restock_qty` is history-only. Use it only for detection, never as a feature.

**Censoring correction (EM style).** On a censored day you know demand ≥ sales.
- Replace the target with `E[D | D ≥ sales]` under the current model mean (`snippets/cond_mean.py`), refit, repeat 2–3 times.
- Better than dropping the days and better than `max(sales, mu)`. Apply to zero-sales censored days as well.
- Start imputing only after a first fit on raw data.

**Component checklist and ridge table (this is what the 1.00 models had).**

| Component | Columns | Ridge |
|---|---|---|
| Weekday per category | category × weekday | ≈ 1 |
| Weekday per store | store × weekday | ≈ 5 |
| Yearly season per category | category × (sin, cos of 1× **and** 2× doy/365.25) | ≈ 1 |
| Global price elasticity | `log(price/ref)` | **light, 0.1–1** |
| Global promo lift, post-promo lags | promo, since-promo 1, 2, 3, 4–7 | **light, 0.1–1** |
| Global trend | linear in time | **light, 0.1–1** |
| Launch age | `exp(-age/14)` for late-starting series | ≈ 1 |
| Per-product **deviation** of elasticity | product × log-price | **strong, ≈ 20** |
| Per-product **deviation** of promo lift | product × promo | **strong, ≈ 20** |
| Per-product **deviation** of trend (optional) | product × time | very strong, ≈ 100 |
| Level per series (product × store) | offset, updated in closed form | shrunk to category, pseudo-count 2–3 |

- The strong ridges belong to the **deviations**, never to the shared/global effect. A global effect with ridge 100 is effectively switched off.
- Products genuinely differ in price sensitivity and promo response. A model with only one global elasticity cannot rank them and loses points when the future price list changes.
- Loosening the ridge on per-product effects made scores worse. When unsure, shrink deviations harder, and keep global effects free.

**Shrunk series level.** `level = (sum_y + k·R_cat) / (sum_mu_without_level + k)` with `k` ≈ 2–3. `R_cat` is the same ratio summed over the category. This barely moves long series and stabilizes new or sparse ones. If a series has zero valid days, it gets the category ratio.

**Price as relative log-price.**
- Feature = `log(price / ref)`. `ref` is the median historical non-promo price. Clip to about ±1.5.
- Price and promo are correlated, so include *both* and regularize.

**Features must be continuous across the history/future boundary.** Every feature is one formula computed over all `T+H` days (time index, launch age, days since promo, harmonics). Never zero, freeze or special-case a feature for `d ≥ T`. The fitted coefficient then applies to something the model never saw, and the forecast jumps at day T.

**New products.**
- Their history starts late (leading NaNs). The level comes from the few valid days plus category pooling (shrunk level).
- Seasonality and weekday come from the category. Elasticity is global plus a shrunk deviation.
- The launch-age feature keeps decaying naturally into the future.

**Recent-level adjustment (optional).** `ratio = (sum_y + k)/(sum_mu + k)` over the last 8 weeks on imputed targets, `k` ≈ 30, clipped to [0.5, 2]. Keep it only if the holdout clearly improves.

**Holdout = the last 28 days.**
- Fit on days `< T−28`, forecast `T−28..T−1` with the *known* price/promo/open of those days, and compute WAPE on valid, **non-censored** cells (`snippets/holdout_wape.py`).
- Set `self.validation_wape`.
- Use this number to compare variants (A versus B) inside one run, not only to report it.

## Decision principles
1. **Demand, not sales.** Every average, level or ratio is computed on imputed targets or with censored days excluded.
2. **Everything the future needs must come from future-known arrays**: `price`, `promo`, `is_open`, `dow`, `doy`, `category`.
3. **Closed day → forecast exactly 0.** Use the *future* `is_open`. An open day gets a full-model forecast, even if that weekday used to be closed.
4. **Multiplicative effects, fitted jointly.** One regularized Poisson regression handles confounding.
5. **Shrink towards the pool.** Shared effects are free, deviations are strongly shrunk, and levels are shrunk to the category.
6. **Forecast the expected value.** No sampling and no rounding.
7. **Stay generic.** Derive P, S, T, H and the number of categories and weekdays from the arrays. Remap categories with `np.unique(..., return_inverse=True)`.
8. **Robustness.**
   - Clip the linear predictor before `exp` (−10..12).
   - Cap Newton steps.
   - Guard `np.linalg.solve` with an lstsq fallback.
   - Finish with `nan_to_num`, `maximum(0)` and a shape check.
   - Wrap the model in try/except with a simple fallback, and record why it fired:
   ```python
   except Exception as e:
       self.fallback_reason = repr(e)   # validator prints this
       f = self._fallback()
   ```
   - If you cap forecasts, cap generously (≥ 3× the max of the *imputed* history, and at least a few units). A cap must never bind for a new product or for a future price cut deeper than any seen before.
9. **Time budget.** The validator runs your policy twice within 30 s, so aim for ≲10 s per run. You fit twice (holdout + full). Use float32 design, ~10–20 Newton steps in total, and no grid search.
10. **Build incrementally and never submit unrun code.**
    - Run 1: the checklist model.
    - Later runs: audit against the checklist and add ONE missing item per run.
    - Submit, character for character, the best-scoring version that run_dev executed.

## Common mistakes
- **Submitting code that was never run**, or a "final improvement" made after the last run_dev. Submit the best *run* version.
- **Rewriting instead of extending.** Add columns/terms to the code that already works.
- **Silent fallback.** *Detect*: validator says "FALLBACK ACTIVE", "flat", or "does not fall when prices rise". *Fix*: fix that bug first.
- **Only a global elasticity / promo lift.** *Detect*: validator note "every product reacts identically to a price change". *Fix*: add product × log-price and product × promo deviation columns with ridge ≈ 20.
- **Strong ridge on a global effect** (e.g. 100 on the shared trend). The table says: light on shared, strong on deviations.
- **A feature that changes definition at day T** (launch age zeroed in the future, a trend index restarted). Compute over all D days with one formula.
- **Only one seasonal harmonic per category.** Give each category both harmonics.
- **Unshrunk series levels**: `sum_y/sum_mu` alone is noisy for new products.
- **Mixing T-length and (T+H)-length arrays.** Suffix names, pad once, slice long arrays down.
- **Treating zeros as demand** (closed days, pre-launch NaNs, stockout zeros).
- **Dropping censored days instead of imputing**, or imputing with `max(sales, mu)`.
- **Trusting inventory reconstruction blindly**, or requiring a minimum zero-run length that hides one-day stockouts of fast sellers.
- **Holdout on raw sales including censored days**, or random-day validation.
- **Stopping at a good-but-incomplete first run** when calls remain and the checklist has gaps.

## Self-check
Before submitting, confirm with run_dev (and the validator messages):
1. Valid run: shape `(P, S, H)`, finite, non-negative, and the validator did not time out.
2. No "FALLBACK ACTIVE", "flat", "does not fall when prices rise" or "reacts identically" message.
3. The forecast is exactly 0 where future `is_open == 0`, and positive on open days.
4. The mean forecast on open days is typically 1.0–1.6× recent mean sales.
5. `self.validation_wape` is set from a real last-28-days holdout.
6. **Checklist audit:** go through the component table line by line against your code. Is each row present? Is each ridge on the right kind of effect? Is every feature one formula over all D days?
7. New products get forecasts comparable to their recent valid sales and their category peers.
8. **The code you submit is identical to the code of your best run_dev run.**

## Tips
1. **Never submit unrun or regressed code (most important).**
   - *Observed* (earlier rounds): students replaced a 0.8 model with an unrun richer one and scored 0.00.
   - *Why*: the change was too large and was submitted without a clean run.
   - *Do*: keep a copy of the best-scoring code. Submit it unless a later run of new code scored higher with no validator warnings.
2. **Improve by small additions, not by rewrites.**
   - *Observed*: every gain came from extra columns in a working Newton/IRLS fit, never from a new algorithm.
   - *Do*: add one checklist item per run, each with its ridge. Revert if the score drops.
3. **A hidden crash scored as "the model".**
   - *Observed*: a 0.41 score came with "does not fall when prices rise": the fallback was being scored.
   - *Do*: record `fallback_reason` and fix the crash before anything else.
4. **T versus T+H shape bugs.**
   - *Observed*: a mask was padded twice.
   - *Do*: suffix arrays by their length and check `.shape` right after building them.
5. **Censored zero-sales days were dropped.**
   - *Why*: "a zero day has no information" seems intuitive.
   - *Do*: impute them with `cond_mean_ge` like the other censored days.
6. **Validator timeout = no checks.**
   - *Do*: stay ≲10 s per run: float32, few Newton steps, `.tolist()` in Python loops.
7. **Stopping at 0.94–0.98 after one run with gaps in the model.**
   - *Observed*: this round all four students ran once and submitted. Two got 1.00. Two got 0.98 and 0.94, and their code was missing checklist rows that the 1.00 models had.
   - *Why*: "do not risk a rewrite" was read as "do not touch anything".
   - *Do*: if run 1 scores ≥ 0.99 with no messages, submit. Otherwise save that code, do the checklist audit (Self-check 6), and add ONE missing row per run. Tip 1 means you cannot end lower.
8. **Only a global price elasticity and promo lift (the 0.98 model).**
   - *Observed*: one `log-price` column and one `promo` column for all products.
   - *Why*: the student kept the shared effect and skipped the "deviation" layer.
   - *Do*: add product × log-price and product × promo blocks (ridge ≈ 20) next to the global columns, or fit them per product as a small second-stage Newton on top of the base predictor. The validator now notes when all products react identically.
9. **The strong ridge was put on the global trend (the 0.98 model).**
   - *Observed*: ridge 100 on the single shared trend column, which removed the trend.
   - *Why*: "≈100 for trend" was meant for per-product trend deviations.
   - *Do*: shared effects get ridge 0.1–1; only deviations get 20–100. Check each ridge against the table.
10. **A feature was switched off for future days (the 0.94 model).**
    - *Observed*: the launch-age column was multiplied by `(t < T)`, so it was 0 in the forecast window while non-zero on the last history days.
    - *Why*: the student treated it as a history-only correction.
    - *Do*: one formula over all D days. A decaying feature keeps decaying. Quick check: for each feature column, the values on day T−1 and day T should be neighbours, not a jump.
11. **Half-pooled seasonality and unshrunk levels (the 0.94 and 0.98 models).**
    - *Observed*: per-category columns for the first harmonic only, with the second harmonic global. Series level = plain `sum_y/sum_mu`.
    - *Why*: saving columns. But these cost only 2 columns per category and one line.
    - *Do*: both harmonics per category. Level with pseudo-count 2–3 towards the category ratio.
12. **Minimum zero-run length in the statistical stockout test.**
    - *Observed*: runs were flagged only if ≥ 2–3 days long.
    - *Why*: fear of flagging honest zeros.
    - *Do*: the summed-expected-demand threshold (~8) already protects slow sellers. Drop the length condition.
13. **The holdout was computed but never used.**
    - *Observed*: `validation_wape` was only reported.
    - *Do*: when unsure about one option (recent ratio on/off, cap on/off), compute the holdout WAPE for both within the same run and keep the better one. Only do this if it fits the time budget.
