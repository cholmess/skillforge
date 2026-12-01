import re, unicodedata

_MISSING = {"", "n/a", "na", "none", "null", "unknown", "-", "nan", "?"}

def fold(s):
    """Lowercase and strip accents; placeholders become ''."""
    s = (s or "").strip().lower().replace("ß", "ss").replace("ø", "o").replace("ł", "l")
    if s in _MISSING:
        return ""
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))

def phone_key(raw):
    """Digits only, extension and leading zeros removed; '' if unusable."""
    s = re.sub(r"(ext\.?|x)\s*\d+\s*$", "", (raw or "").lower())
    d = re.sub(r"\D", "", s).lstrip("0")
    if len(d) < 7 or len(set(d)) <= 2:
        return ""
    return d

def phones_agree(a, b):
    """Equal on trailing digits: tolerates a country code on one side only."""
    n = min(len(a), len(b))
    return n >= 7 and a[-n:] == b[-n:] and abs(len(a) - len(b)) <= 3
