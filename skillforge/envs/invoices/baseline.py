"""Score-0 anchor: a simple regex extractor, the kind of thing written in ten minutes.

It assumes the first line is the vendor, day/month/year dates, a dot or comma decimal mark
guessed per number, and reads the last amount on the subtotal / tax / total lines. It does not
read line items and never flags. A valid Policy module (runs in the sandbox too).
"""

import re

AMOUNT = re.compile(r"-?\d[\d.,' ]*\d")
NUMBER_LINE = re.compile(r"(?:no\.?|nr\.?|n°|nº|#|nummer|number|numero|número)\s*:?\s*(\S+)", re.I)
DATE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")
ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def _num(s):
    s = s.replace(" ", "").replace("'", "")
    if "," in s and (s.rfind(",") > s.rfind(".")):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    return s


class Policy:
    def __init__(self, batch=None):
        pass

    def extract(self, text):
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        out = {"vendor": lines[0] if lines else "", "number": "", "date": "", "currency": "",
               "lines": [], "subtotal": None, "taxes": None, "total": None, "flags": []}
        for l in lines:
            m = NUMBER_LINE.search(l)
            if m:
                out["number"] = m.group(1)
                break
        m = ISO.search(text)
        if m:
            out["date"] = m.group(0)
        else:
            m = DATE.search(text)
            if m:
                out["date"] = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
        for sym, code in (("€", "EUR"), ("EUR", "EUR"), ("$", "USD"), ("£", "GBP"), ("CHF", "CHF")):
            if sym in text:
                out["currency"] = code
                break
        for l in lines:
            low = l.lower()
            nums = AMOUNT.findall(l)
            if not nums:
                continue
            if "subtotal" in low or "zwischensumme" in low or "subtotaal" in low:
                out["subtotal"] = _num(nums[-1])
            elif any(k in low for k in ("vat", "tax", "mwst", "btw", "iva", "tva")) and "%" in l:
                out["taxes"] = _num(nums[-1])
            elif "total" in low or "gesamt" in low or "totaal" in low:
                out["total"] = _num(nums[-1])
        return out
