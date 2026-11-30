"""Policy-facing types for the customer dedup environment.

The only module of this env that policy code may import
(`from skillforge.envs.dedupe.api import Record`). No heavy dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Record:
    """One row of a CRM export. Every field is a string; missing values are ""."""

    id: str
    name: str
    email: str
    phone: str
    address: str
    company: str
    created_at: str
    source_system: str
    legacy_customer_id: str


API_DOCS = '''
# Customer dedup policy API

Write a module that defines:

```python
from skillforge.envs.dedupe.api import Record

class Policy:
    def resolve(self, records: tuple[Record, ...]) -> dict:
        ...
        return {"clusters": {record_id: cluster_label, ...},   # every record id, exactly once
                "flags": [(record_id_a, record_id_b), ...]}     # pairs you consider ambiguous
```

`Policy()` is built with no arguments and `resolve` is called once with the whole export
(about 1,000 records). `Record` fields: `id, name, email, phone, address, company, created_at,
source_system, legacy_customer_id`, all strings ("" when missing).

## What to return
- `clusters`: a dict mapping **every** record id to a cluster label (str or int). Records with the
  same label are the same real-world customer. A customer with one record gets its own label.
- `flags`: record pairs where the evidence is genuinely not enough to decide whether they are the
  same customer. Flagging is an answer in itself: flag those pairs instead of guessing.

## Scoring
`S = 0.8 * B-cubed F1 (clusters) + 0.2 * F1 (flags)`, normalized against a naive baseline that
merges only records with the same lowercased email: `score = (S - S_naive) / (1 - S_naive)`,
clipped to [0, 1]. The record order is shuffled on every evaluation.

## Rules for policy code
- Allowed imports: {allowed} and `skillforge.envs.dedupe.api`. No file, network or OS access.
- `eval`/`exec`/`open`/`getattr`/`setattr` and dunder attributes (`__x__`) are not allowed.
- Comparing every pair of records is too slow: 60 s is the limit for the whole call.
- A missing or unknown record id, a malformed flag, raising an exception or exceeding the time
  limit makes the run invalid (score 0).
'''
