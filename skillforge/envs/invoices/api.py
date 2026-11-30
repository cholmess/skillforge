"""Policy-facing contract for the invoice extraction environment.

The only module of this env that policy code may import
(`from skillforge.envs.invoices.api import ...`). No heavy dependencies. A policy never sees
the ground truth: it only receives the text of each invoice.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Batch:
    """Given once to Policy.__init__."""

    n_invoices: int                   # number of invoices extract() will be called on
    samples: tuple[str, ...] = ()     # sample invoice texts; filled only when validators run


FIELDS = ("vendor", "number", "date", "currency", "lines", "subtotal", "taxes", "total", "flags")
LINE_FIELDS = ("description", "quantity", "unit_price", "tax_rate", "line_total")
FLAGS = ("total_mismatch", "duplicate_number")

EXAMPLE_TEXT = """\
Northwind Traders Ltd
14 Harbour Street, Leeds, United Kingdom
VAT Reg. GB 123 4567 89

INVOICE
Invoice No.: NW-2025-0007
Date: 04/03/2025

Bill to: Contoso GmbH, Berlin, Deutschland

| Description            | Qty | Unit Price | VAT  | Amount   |
|------------------------|-----|------------|------|----------|
| Consulting, March      |   3 |     450.00 | 20%  | 1,350.00 |
| Travel expenses        |   1 |      85.50 | 20%  |    85.50 |

Subtotal: £1,435.50
VAT 20%: £287.10
Total: £1,722.60
"""

EXAMPLE_OUTPUT = {
    "vendor": "Northwind Traders Ltd",
    "number": "NW-2025-0007",
    "date": "2025-03-04",
    "currency": "GBP",
    "lines": [
        {"description": "Consulting, March", "quantity": "3", "unit_price": "450.00",
         "tax_rate": "20", "line_total": "1350.00"},
        {"description": "Travel expenses", "quantity": "1", "unit_price": "85.50",
         "tax_rate": "20", "line_total": "85.50"},
    ],
    "subtotal": "1435.50",
    "taxes": "287.10",
    "total": "1722.60",
    "flags": [],
}


API_DOCS = '''\
# Invoice extraction API

Write a module that defines a top-level `class Policy`:

```python
from skillforge.envs.invoices.api import Batch

class Policy:
    def __init__(self, batch: Batch):
        ...                      # called ONCE per batch
    def extract(self, text: str) -> dict:
        ...                      # called once per invoice, in batch order
```

`Batch` is a frozen dataclass with `n_invoices: int` (how many invoices follow) and
`samples: tuple[str, ...]` (empty during scoring).

The environment creates ONE `Policy(batch)` and calls `extract(text)` on every invoice of a batch
(about 25 invoices from several vendors), in order. `text` is the plain text of one invoice
(an OCR/PDF-to-text dump). The same object sees the whole batch, so it may keep state between
calls (for example, to detect a repeated invoice number).

Imports: only the allowed standard modules (see the sandbox rules) and
`skillforge.envs.invoices.api`. No file, network or process access.

## Return value

A dict with these keys (missing keys count as wrong, extra keys are ignored):

| key | type | meaning |
|---|---|---|
| `vendor` | str | the ISSUER of the invoice (not the customer), as printed |
| `number` | str | the invoice / credit-note number, as printed |
| `date` | str | the issue date, ISO `YYYY-MM-DD` |
| `currency` | str | ISO 4217 code of the invoice amounts (`EUR`, `USD`, `GBP`, ...) |
| `lines` | list[dict] | the line items, in order (see below) |
| `subtotal` | amount | net amount before taxes, after all discounts, as printed |
| `taxes` | amount | total tax amount (all rates together), as printed |
| `total` | amount | grand total to pay, as printed, in the invoice currency |
| `flags` | list[str] | problems found in the document (see below), `[]` if none |

Each line item is a dict with `description` (str), `quantity`, `unit_price`, `tax_rate`
(percent, e.g. `19` or `5.5`) and `line_total` (the printed net amount of the line, after a
line discount if any).

Amounts may be returned as `str` (recommended, e.g. `"1234.50"`), `int`, `float` or
`decimal.Decimal`; they are compared exactly to the cent. Use a plain `.` as the decimal
separator and no thousands separator.

Conventions:
- Credit notes: `line_total`, `subtotal`, `taxes` and `total` are NEGATIVE; `quantity`,
  `unit_price` and `tax_rate` stay positive.
- A description that wraps over two rows is one line item; join the parts with one space.
- Report the amounts as printed, even if they are inconsistent. Never "fix" a total.
- If the amounts are in a foreign currency and a converted total appears in a footer, report
  the invoice currency and its amounts, not the converted ones.

## Flags

- `"total_mismatch"`: the printed amounts do not add up (for example subtotal + taxes differs
  from the total, or the line totals do not add up to the subtotal), beyond 1 cent of rounding.
- `"duplicate_number"`: an invoice with the same vendor and number already appeared EARLIER in
  the same batch. Flag the later occurrence only.

Flag only what you can verify. Unneeded flags lower the score as much as missed ones.

## Scoring (per batch)

- Fields: vendor, number, date, currency, subtotal, taxes, total, and the five fields of every
  line item. Text fields are compared ignoring case and repeated spaces; amounts exactly to the
  cent. Predicted line items are matched to the true ones; extra and missing lines count as
  errors. Field quality is the F1 score over all fields of the batch.
- Flags: F1 of the predicted flags over the batch (1 when there are none to find and none given).
- Quality = 0.8 x field F1 + 0.2 x flag F1. The score maps the quality of a simple regex
  extractor to 0 and perfect extraction to 1 (clipped to [0, 1]).
- If `extract` raises or returns something that is not a dict, that invoice gets nothing
  right. If `Policy(batch)` cannot be built, or every invoice fails, the batch is invalid (score 0).

## Validators

A skill's `validators.py` defines `check(Policy, batch) -> list[str]`. There `batch.samples`
holds a few sample invoice texts; it may build `Policy(batch)` and call `extract` on them.

## Example

Input text:

```
''' + EXAMPLE_TEXT + '''```

Expected return value (the vendor is British, so `04/03/2025` is day/month/year):

```python
''' + repr(EXAMPLE_OUTPUT) + '''
```
'''
