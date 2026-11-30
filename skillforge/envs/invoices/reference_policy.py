"""A strong hand-written extractor (the dry-run policy and the calibration upper anchor).

Never shown to the arms, the teacher or the mentor. Structural rather than template-specific:
it finds the totals block from the bottom, the table between its header and the first blank
line, infers the decimal mark per document and the date order from the vendor's country, and
uses arithmetic both to tell a discount column from a tax column and to raise flags.
"""

import re
from decimal import Decimal, InvalidOperation

MONTHS = {}
for _names in (
    "january february march april may june july august september october november december",
    "januar februar märz april mai juni juli august september oktober november dezember",
    "januari februari maart april mei juni juli augustus september oktober november december",
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
    "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
    "januari februari mars april maj juni juli augusti september oktober november december",
):
    for _i, _n in enumerate(_names.split()):
        MONTHS[_n] = _i + 1

COUNTRY_CURRENCY = {"usa": "USD", "united kingdom": "GBP", "schweiz": "CHF", "sverige": "SEK"}
SYMBOLS = (("CHF", "CHF"), ("SEK", "SEK"), ("EUR", "EUR"), ("USD", "USD"), ("GBP", "GBP"),
           ("€", "EUR"), ("£", "GBP"), ("$", "USD"), (" kr", "SEK"))
DATE_WORDS = ("dat", "fecha", "issued", "utfärdad")
DUE_WORDS = ("due", "fällig", "verval", "vencim", "échéance", "scadenza", "förfallo")
OCR = {"O": "0", "o": "0", "l": "1", "I": "1", "S": "5"}
CENT = Decimal("0.01")


def fix_ocr(s):
    """Swap O/l/I/S for digits only when they sit next to a digit or a number separator."""
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"(?<=[\d.,'])[OolIS]|[OolIS](?=[\d.,'][\d])|(?<=[\s(-])[OolIS](?=\d)",
                   lambda m: OCR[m.group(0)], s)
    return s


class Policy:
    def __init__(self, batch=None):
        self.seen = set()

    # ------------------------------------------------------------ numbers

    def amounts(self, line):
        """Signed Decimal amounts with exactly 2 decimals in a line, in order."""
        d = re.escape(self.dec)
        th = "[.' ]" if self.dec == "," else "[,' ]"
        pat = rf"(\(?)(-?)(\d{{1,3}}(?:{th}\d{{3}})+{d}\d{{2}}|\d+{d}\d{{2}})(?!\d)(-?)(\)?)"
        out = []
        for m in re.finditer(pat, line):
            v = self.to_dec(m.group(3))
            if m.group(2) or m.group(4) == "-" or (m.group(1) and m.group(5)):
                v = -v
            out.append(v)
        return out

    def to_dec(self, s):
        s = s.replace(" ", "").replace("'", "")
        s = s.replace(".", "").replace(",", ".") if self.dec == "," else s.replace(",", "")
        try:
            return Decimal(s)
        except InvalidOperation:
            return None

    def plain(self, cell):
        cell = cell.strip().rstrip("%").strip()
        if not re.fullmatch(r"\(?-?[\d.,' ]+-?\)?", cell) or not re.search(r"\d", cell):
            return None
        neg = cell.startswith("-") or cell.endswith("-") or cell.startswith("(")
        v = self.to_dec(cell.strip("()-"))
        return -v if (v is not None and neg) else v

    # ------------------------------------------------------------ main

    def extract(self, text):
        raw = text.splitlines()
        lines = [fix_ocr(l) for l in raw]
        commas = len(re.findall(r"\d,\d{2}(?!\d)", "\n".join(lines)))
        dots = len(re.findall(r"\d\.\d{2}(?!\d)", "\n".join(lines)))
        self.dec = "," if commas > dots else "."

        vendor, country = "", ""
        for l in raw:
            s = l.strip()
            if s and ":" not in s and not s.isupper():
                vendor = s
                break
        for l in raw:
            if ":" not in l and "," in l:
                tail = l.rsplit(",", 1)[1].strip().lower()
                if tail in COUNTRY_CURRENCY or tail.isalpha():
                    country = tail
                    break

        number, date_s = "", ""
        for l, fixed in zip(raw, lines):
            if ":" not in l or "|" in l:
                continue
            label, value = l.split(":", 1)
            lab = label.strip().lower()
            if any(w in lab for w in DUE_WORDS) or "iban" in l.lower():
                continue
            if any(w in lab for w in DATE_WORDS):
                if not date_s:
                    date_s = fixed.split(":", 1)[1].strip()
            elif not number and re.search(r"\d", value) and not self.amounts(fixed):
                number = value.strip()
        date = self.parse_date(date_s, country)

        currency = ""
        for l in raw:
            m = re.match(r"\s*[^:]+:\s*([A-Z]{3})\s*$", l)
            if m and m.group(1) in ("EUR", "USD", "GBP", "CHF", "SEK"):
                currency = m.group(1)
        total_i = None
        for i in range(len(lines) - 1, -1, -1):
            if self.amounts(lines[i]) and "=" not in lines[i] and "iban" not in lines[i].lower():
                total_i = i
                break
        if total_i is not None and not currency:
            for sym, code in SYMBOLS:
                if sym in raw[total_i]:
                    currency = code
                    break
        if not currency:
            currency = COUNTRY_CURRENCY.get(country, "EUR")

        block = []
        i = total_i
        while i is not None and i >= 0 and lines[i].strip() and self.amounts(lines[i]):
            block.insert(0, i)
            i -= 1
        subtotal = taxes = total = discount = None
        if block:
            total = self.amounts(lines[block[-1]])[-1]
            seen_sub = False
            for j in block[:-1]:
                a = self.amounts(lines[j])[-1]
                if "%" in lines[j] and not seen_sub:
                    discount = a
                elif not seen_sub:
                    subtotal, seen_sub = a, True
                else:
                    taxes = (taxes or Decimal(0)) + a
        single_rate = None
        if block:
            rates = [self.plain(m) for j in block[1:-1] for m in re.findall(r"(\d+(?:[.,]\d+)?)\s*%", lines[j])[:1]]
            rates = [r for r in rates if r is not None]
            if len(rates) == 1:
                single_rate = rates[0]

        items = self.parse_table(lines, block[0] if block else len(lines), single_rate)

        flags = []
        if subtotal is not None and taxes is not None and total is not None:
            if abs(subtotal + taxes - total) > CENT:
                flags.append("total_mismatch")
            elif items and all(it["line_total"] is not None for it in items):
                s = sum(it["line_total"] for it in items) + (discount or 0)
                if abs(s - subtotal) > CENT:
                    flags.append("total_mismatch")
        key = (" ".join(vendor.lower().split()), number)
        if key in self.seen:
            flags.append("duplicate_number")
        self.seen.add(key)

        return {
            "vendor": vendor, "number": number, "date": date, "currency": currency,
            "lines": [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in it.items()} for it in items],
            "subtotal": str(subtotal) if subtotal is not None else None,
            "taxes": str(taxes) if taxes is not None else None,
            "total": str(total) if total is not None else None, "flags": flags,
        }

    def parse_date(self, s, country):
        s = s.strip()
        m = re.search(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})", s)
        if m:
            return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        m = re.search(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            d, mo = (b, a) if country == "usa" else (a, b)
            return f"{m.group(3)}-{mo:02d}-{d:02d}"
        words = re.findall(r"[^\W\d_]+", s.lower())
        nums = re.findall(r"\d+", s)
        mo = next((MONTHS[w] for w in words if w in MONTHS), None)
        year = next((n for n in nums if len(n) == 4), None)
        day = next((n for n in nums if len(n) <= 2), None)
        if mo and year and day:
            return f"{year}-{mo:02d}-{int(day):02d}"
        return ""

    def parse_table(self, lines, end, single_rate):
        items, start = [], None
        for i, l in enumerate(lines[:end]):
            if re.fullmatch(r"\s*\|?[-|\s]{10,}\|?\s*", l) and "-" in l:
                start = i + 1
        if start is None:  # stacked layout: "k) description" then "q x p ... = total"
            cur = None
            for l in lines[:end]:
                m = re.match(r"\s*\d+\)\s+(.*)", l)
                n = re.match(r"\s*(\S+)\s+x\s+(\S+)(.*)=\s*(\S+)\s*$", l)
                if m and not n:
                    cur = {"description": m.group(1).strip(), "quantity": None, "unit_price": None,
                           "tax_rate": None, "line_total": None}
                    items.append(cur)
                elif n and cur is not None:
                    pcts = [self.plain(p) for p in re.findall(r"(\d+(?:[.,]\d+)?)\s*%", n.group(3))]
                    self.fill(cur, self.plain(n.group(1)), self.plain(n.group(2)),
                              self.plain(n.group(4)), pcts, single_rate)
                elif cur is not None and l.strip() and cur["quantity"] is None:
                    cur["description"] += " " + l.strip()
            return items
        for l in lines[start:end]:
            if not l.strip():
                break
            cells = [c.strip() for c in l.strip().strip("|").split("|")] if "|" in l else re.split(r"\s{2,}", l.strip())
            text = [c for c in cells if c and self.plain(c) is None]
            nums = [c for c in cells if c and self.plain(c) is not None and "%" not in c]
            pcts = [self.plain(c) for c in cells if c and "%" in c and self.plain(c) is not None]
            if not nums:
                if items and text:
                    items[-1]["description"] += " " + " ".join(text)
                continue
            it = {"description": " ".join(text), "quantity": None, "unit_price": None, "tax_rate": None,
                  "line_total": None}
            vals = [self.plain(c) for c in nums]
            if len(vals) >= 3:
                self.fill(it, vals[0], vals[1], vals[-1], pcts, single_rate)
            items.append(it)
        return items

    def fill(self, it, q, p, total, pcts, single_rate):
        it["quantity"], it["unit_price"], it["line_total"] = q, p, total
        rate = None
        if q is not None and p is not None and total is not None:
            gross = abs(q * p)
            for x in pcts:
                if x is not None and abs((gross * (1 - x / 100)).quantize(CENT) - abs(total)) <= CENT \
                        and abs(gross - abs(total)) > CENT:
                    continue  # this percentage is the discount
                rate = x
        if rate is None and len(pcts) == 1 and single_rate is not None and pcts[0] != single_rate:
            rate = single_rate
        it["tax_rate"] = rate if rate is not None else single_rate
