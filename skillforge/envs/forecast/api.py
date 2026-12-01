"""Policy-facing module for the demand-forecasting environment.

The only module of this env that policy code may import
(`from skillforge.envs.forecast.api import Problem`). Only numpy; no heavy dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Problem:
    """Everything the policy knows. T = history_days, H = horizon, D = T + H (history + future).

    Arrays are indexed [product, store, day] and day 0 is the first day of the history.
    """

    n_products: int
    n_stores: int
    history_days: int          # T
    horizon: int               # H: number of days to forecast, days T .. T+H-1
    sales: np.ndarray          # (P, S, T) units SOLD per day. NaN before the product launched.
    price: np.ndarray          # (P, S, D) selling price per day, future included (announced prices)
    promo: np.ndarray          # (P, S, D) 1.0 on promotion days, future calendar included
    is_open: np.ndarray        # (S, D) 1.0 when the store is open, future included
    restock_qty: np.ndarray    # (P, S, D) units delivered that day; NaN in the future
    category: np.ndarray       # (P,) int product category
    dow: np.ndarray            # (D,) day of week 0..6 of each day
    doy: np.ndarray            # (D,) day of year 0..364 of each day


API_DOCS = '''
# Demand forecasting policy API

Write a module that defines:

```python
import numpy as np
from skillforge.envs.forecast.api import Problem

class Policy:
    def __init__(self, problem: Problem):
        ...

    def forecast(self) -> np.ndarray:
        ...  # shape (n_products, n_stores, horizon): expected DEMAND for days T .. T+H-1
```

## The data (`Problem`, all numpy arrays, indexed [product, store, day])
- `sales[p, s, t]` for the T = 730 past days: units sold. NaN before a product existed (new products
  have a short history). Sales are what the store sold, **not** what customers wanted.
- `price`, `promo` (0/1), for all D = T + 28 days: the future price list and promotion calendar
  are known. `is_open[s, d]` is 1 when the store is open (also announced for the future).
- `restock_qty[p, s, d]`: units delivered to the store that day, history only (NaN in the future).
- `category[p]`, `dow[d]` (day of week), `doy[d]` (day of year).

## The task
Forecast the **demand** for the next `H = 28` days for every product and store. Demand is
what customers would buy if the shelf were never empty. You are scored against the real
demand of the future days, which is random around its expected value, so the best forecast is the
expected value, not a sample.

## Scoring
`WAPE = sum(|forecast - demand|) / sum(demand)` over all products, stores and the 28 days.
`score = 1 - (WAPE - WAPE_ref) / max(WAPE_naive - WAPE_ref, 1e-6)`, clipped to [0, 1], averaged
over 10 random futures. `WAPE_naive` is a seasonal-naive forecast (average of the same weekday
over the last 4 weeks, zero when the store is closed) which scores 0; `WAPE_ref` is a strong reference model which scores 1.
The score is evaluated on other datasets than the ones you can see, where conditions differ
(prices, store operations, stock levels), so a model that only memorizes the history will fail.

## Rules for policy code
- Allowed imports: `math, collections, heapq, itertools, numpy, functools, typing, dataclasses,
  enum, bisect` and `skillforge.envs.forecast.api`. No scikit-learn, pandas, files or network.
- `eval`/`exec`/`open`/`getattr`/`setattr` and dunder attributes (`__x__`) are not allowed.
- Wrong shape, NaN or infinite values, an exception, or exceeding the time limit (60 s) make the
  run invalid (score 0). Negative values are clipped to 0.
- Optional: set `self.validation_wape` (a float) to the WAPE you estimated for your own model on
  a held-out period. It is reported next to the real error and does not change the score.
'''
