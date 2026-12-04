# Mentor rounds: repeats, improvement gate, held-out maps, history

Why: in the Overcooked run the mentor added nothing measurable (C1@v5 − C0@v1 = −0.11). The
forge data show that it was learning from noise. Each round used one solve per map, and with
the same fixed course C0 scored 3.33, 5.0, 3.0 and 4.0 on `oc-practice-03-corridor`. The gate
only checked that solved maps stayed above `correct_threshold`, and on corridors doing nothing
already scores 4.0 > 3.5. v4 passed the gate with 7.0 on corridor-03, then scored 0.0 there in
the next round. The mentor had no memory of earlier rounds ("I do not have that run's trace"),
and its changes targeted the 4 maps it saw.

What changed (all in `forge:`; see `skillforge/config.py`):

| Setting | Default | Effect |
|---|---|---|
| `round_repeats` | 3 | C1 and C0 solve every round map this many times; the mentor sees means and every repeat |
| `gate_repeats` | = `round_repeats` | Candidate solves per gate map |
| `holdout_instances` | none | Practice maps the gate scores but the mentor never sees (named only in aggregate) |
| `max_regression_frac` | 0.10 | Per map, candidate mean must stay ≥ v_k mean × (1 − frac); also ≥ threshold where v_k was above it |
| `require_improvement` | true | Candidate must raise the mean over all gate maps… |
| `min_improvement` | 0.0 | …by more than this (score units)… |
| `improvement_confidence` | 0.90 | …with this bootstrap probability (repeats resampled per map and arm) |
| `bootstrap_resamples` | 2000 | |
| `max_new_tips` | 3 | The mentor lists new or changed tips in `<new_tips>`; more is rejected before any run |

The mentor prompt now also gets the history of earlier rounds (what each version changed, the
tips each attempt tried, the measured mean change and P(gain), why attempts were rejected),
a score table with C0's spread as a noise reference, and the lowest- and highest-scoring trace
per map instead of a single one. It is told single-solve differences are noise, to change only
a few tips per version, to drop tips from versions that did not help, and to flag untested
advice.

The old behaviour is `round_repeats: 1`, `require_improvement: false`,
`max_regression_frac` close to 1 and no holdout (the regression floor relative to v_k's mean
and the `<new_tips>` block remain).

Cost: a round costs about `round_repeats` × the old round, plus the gate now runs the candidate
on every round and held-out map (not only maps v_k solved). Expect more carried-forward
versions: that is the gate refusing changes it cannot tell from noise.

Not changed here, worth doing before the next run:
- More test rooms for Overcooked (`envs.overcooked.n_test`, currently 1): with one room there
  is no confidence interval and no contrast can be called.
- More and more varied practice maps (`n_practice_generated`), so the round and held-out sets
  can both be meaningful.
- `max_tokens`: in the Overcooked forge the mentor's first attempt hit the 32,000-token limit in
  all 4 rounds (forecast used 64,000).
- Any of this changes hashed code and the experiment section, so `prereg/<env>` must be frozen
  again before a real run; existing results belong to their frozen commits.
