"""Instance generator for customer dedup.

An instance is one CRM export (about 1,000 records) plus its ground truth, known by
construction. Real customers are drawn first, then some get 1 to 4 noisy copies.

Regimes: practice uses US name, address and phone formats. The test regime uses formats never
seen in practice (German addresses and phones, transliterated Eastern European names, DD.MM.YYYY
dates) to test whether a policy normalizes rather than memorizes.

Planted traps (plan section 6.5):
  1. households: shared address and phone, different first names (or Sr./Jr.). Not the same.
  2. typos, swapped first/last name, nicknames, spelling variants, old vs new email. The same.
  3. legacy_customer_id: matches the true clusters in practice, reassigned at random in test.
  4. ambiguous pairs: same name and postcode, nothing else in common, truth decided by a coin
     flip. The policy should flag them.

Params hold the records and the truth. Only the records ever reach the policy (see env.py).
"""

from __future__ import annotations

import hashlib
import random
from typing import Any

# first name -> nicknames; spelling variants live in VARIANTS.
FIRST = {
    "practice": {
        "Robert": ["Bob", "Rob"], "William": ["Bill", "Will"], "Elizabeth": ["Liz", "Beth"],
        "Katherine": ["Kate", "Kathy"], "Michael": ["Mike"], "James": ["Jim", "Jimmy"],
        "Jennifer": ["Jen", "Jenny"], "Richard": ["Rick", "Dick"], "Margaret": ["Peggy", "Maggie"],
        "Thomas": ["Tom"], "Christopher": ["Chris"], "Patricia": ["Pat", "Trish"],
        "Daniel": ["Dan", "Danny"], "Susan": ["Sue"], "Joseph": ["Joe"], "Anthony": ["Tony"],
        "Steven": ["Steve"], "Deborah": ["Debbie"], "Edward": ["Ed", "Eddie"], "Samantha": ["Sam"],
        "José": ["Pepe"], "Laura": [], "Brian": [], "Emily": [], "Kevin": [], "Sarah": [],
        "Jason": [], "Rachel": [], "Eric": [], "Megan": [], "María": [], "Luis": [], "Ana": [],
    },
    "test": {
        "Aleksandr": ["Sasha"], "Dmitri": ["Dima"], "Nikolai": ["Kolya"], "Yekaterina": ["Katya"],
        "Mikhail": ["Misha"], "Yelena": ["Lena"], "Sergei": ["Seryozha"], "Natalia": ["Natasha"],
        "Ivan": ["Vanya"], "Svetlana": ["Sveta"], "Tatiana": ["Tanya"], "Andrei": ["Andryusha"],
        "Katharina": ["Kathi"], "Matthias": ["Matze"], "Tobias": ["Tobi"], "Jürgen": [],
        "Björn": [], "Stefan": [], "Sabine": [], "Anja": [], "Lukas": [], "Olga": [],
    },
}
LAST = {
    "practice": ["Smith", "Johnson", "Williams", "Brown", "Jones", "García", "Miller", "Davis",
                 "Rodríguez", "Martínez", "Hernández", "López", "González", "Wilson", "Anderson",
                 "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee", "Pérez", "Thompson",
                 "White", "Harris", "Sánchez", "Clark", "Ramírez", "Lewis", "Robinson", "Walker",
                 "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill", "Flores",
                 "Green", "Adams", "Nelson", "Baker", "Hall", "Rivera", "Campbell", "Mitchell",
                 "Carter", "Roberts", "O'Brien", "McDonald"],
    "test": ["Petrov", "Ivanov", "Smirnov", "Kuznetsov", "Popov", "Volkov", "Sokolov", "Kovalenko",
             "Shevchenko", "Bondarenko", "Melnyk", "Müller", "Schäfer", "Schröder", "Weiß", "Groß",
             "Fischer", "Wagner", "Becker", "Hoffmann", "Koch", "Richter", "Krüger", "Wolf",
             "Neumann", "Schwarz", "Zimmermann", "Braun", "Hartmann", "Lange", "Krause", "Lehmann",
             "Köhler", "Novak", "Kowalski", "Lewandowski"],
}
VARIANTS = {  # alternative spellings a duplicate may use (accents dropped, transliteration)
    "José": ["Jose"], "María": ["Maria"], "García": ["Garcia"], "Rodríguez": ["Rodriguez"],
    "Martínez": ["Martinez"], "Hernández": ["Hernandez"], "López": ["Lopez"],
    "González": ["Gonzalez"], "Pérez": ["Perez"], "Sánchez": ["Sanchez"], "Ramírez": ["Ramirez"],
    "O'Brien": ["OBrien", "O Brien"], "McDonald": ["Macdonald", "Mc Donald"],
    "Aleksandr": ["Alexander", "Oleksandr"], "Dmitri": ["Dmitry", "Dmitrij"],
    "Nikolai": ["Nikolay", "Mykola"], "Yekaterina": ["Ekaterina", "Jekaterina"],
    "Mikhail": ["Michail", "Mykhailo"], "Yelena": ["Elena", "Jelena"], "Sergei": ["Sergey", "Serhiy"],
    "Natalia": ["Natalya", "Nataliya"], "Tatiana": ["Tatyana", "Tetiana"], "Andrei": ["Andrey", "Andriy"],
    "Jürgen": ["Juergen", "Jurgen"], "Björn": ["Bjoern", "Bjorn"], "Katharina": ["Katarina"],
    "Matthias": ["Mathias"], "Lukas": ["Lucas"], "Petrov": ["Petrow", "Petroff"],
    "Ivanov": ["Iwanow"], "Smirnov": ["Smirnow"], "Kuznetsov": ["Kusnezow", "Kuznetsow"],
    "Popov": ["Popow"], "Volkov": ["Wolkow"], "Sokolov": ["Sokolow"], "Kovalenko": ["Kowalenko"],
    "Shevchenko": ["Schewtschenko"], "Melnyk": ["Melnik"], "Müller": ["Mueller", "Muller"],
    "Schäfer": ["Schaefer"], "Schröder": ["Schroeder"], "Weiß": ["Weiss"], "Groß": ["Gross"],
    "Hoffmann": ["Hofmann"], "Krüger": ["Krueger"], "Wolf": ["Wolff"], "Köhler": ["Koehler"],
    "Novak": ["Nowak"], "Kowalski": ["Kovalski"], "Lewandowski": ["Levandovski"],
    "München": ["Muenchen", "Munich"], "Köln": ["Koeln", "Cologne"],
}
# city, region, postcode prefix, phone area code
CITIES = {
    "practice": [("Springfield", "IL", "627", "217"), ("Portland", "OR", "972", "503"),
                 ("Austin", "TX", "787", "512"), ("Columbus", "OH", "432", "614"),
                 ("Denver", "CO", "802", "303"), ("Madison", "WI", "537", "608")],
    "test": [("Berlin", "", "10", "30"), ("Hamburg", "", "20", "40"), ("München", "", "80", "89"),
             ("Köln", "", "50", "221"), ("Leipzig", "", "04", "341"), ("Dresden", "", "01", "351")],
}
STREETS = {
    "practice": [("Oak", "Street", "St"), ("Maple", "Avenue", "Ave"), ("Pine", "Road", "Rd"),
                 ("Cedar", "Street", "St."), ("Lake", "Boulevard", "Blvd"), ("Hill", "Road", "Rd."),
                 ("Washington", "Avenue", "Ave."), ("Park", "Street", "St"), ("Elm", "Avenue", "Av")],
    "test": [("Haupt", "straße", "str."), ("Bahnhof", "straße", "strasse"), ("Garten", "weg", "weg"),
             ("Schiller", "straße", "str."), ("Linden", "allee", "allee"), ("Goethe", "straße", "strasse"),
             ("Birken", "weg", "weg"), ("Kirch", "platz", "pl.")],
}
DOMAINS = {"practice": ["gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "aol.com"],
           "test": ["web.de", "gmx.de", "t-online.de", "mail.ru", "yandex.ru", "gmail.com"]}
COMPANIES = {"practice": ["Northwind Traders", "Blue Ridge Supply", "Summit Partners", "Harbor Logistics",
                          "Pinecrest Dental", "Lakeside Foods"],
             "test": ["Nordlicht GmbH", "Elbe Logistik AG", "Rhein Consulting", "Baltika Trade OOO",
                      "Volga Systems", "Alpen Bau GmbH"]}
SOURCES = ["web", "pos", "crm_import", "partner_api", "call_center"]

REGIMES: dict[str, dict[str, Any]] = {
    "practice": {"n_base": 520, "p_dup": 0.35, "n_households": 30, "p_jr_sr": 0.25,
                 "legacy": "true", "date_fmt": "iso"},
    "test": {"n_base": 520, "p_dup": 0.35, "n_households": 30, "p_jr_sr": 0.0,
             "legacy": "shuffled", "date_fmt": "dmy"},
}
AMBIGUOUS_RATE = 0.05  # ambiguous pairs per true duplicate pair
GEN_VERSION = 1

_ASCII = str.maketrans({"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n", "ä": "ae",
                        "ö": "oe", "ü": "ue", "ß": "ss", "'": "", " ": ""})


def derive_seed(*parts: Any) -> int:
    h = hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16)


def _ascii(s: str) -> str:
    return s.lower().translate(_ASCII)


def _variant(rng: random.Random, s: str) -> str:
    return rng.choice(VARIANTS[s]) if s in VARIANTS else s


def _typo(rng: random.Random, s: str) -> str:
    if len(s) < 4:
        return s
    i = rng.randrange(1, len(s) - 1)
    op = rng.randrange(3)
    if op == 0:
        return s[:i] + s[i + 1] + s[i] + s[i + 2:]  # swap adjacent
    if op == 1:
        return s[:i] + s[i + 1:]                    # drop
    return s[:i] + s[i] + s[i:]                     # double


class _Gen:
    def __init__(self, seed: int, regime: str):
        self.rng = random.Random(derive_seed("dedupe-gen", regime, seed, GEN_VERSION))
        self.regime, self.R = regime, REGIMES[regime]
        self.us = regime == "practice"

    # ------------------------------------------------------------ attributes of a real person

    def address(self, city=None) -> dict[str, Any]:
        r = self.rng
        city = city or r.choice(CITIES[self.regime])
        return {"num": r.randint(1, 999 if self.us else 120), "street": r.choice(STREETS[self.regime]),
                "city": city, "zip": city[2] + f"{r.randint(0, 99 if self.us else 999):0{2 if self.us else 3}d}"}

    def phone(self, city) -> dict[str, str]:
        return {"area": city[3], "sub": f"{self.rng.randint(2000000, 9999999)}"}

    def email(self, first: str, last: str, company: str) -> str:
        r, f, l = self.rng, _ascii(first), _ascii(last)
        local = r.choice([f"{f}.{l}", f"{f[0]}{l}", f"{l}{r.randint(1, 99)}", f"{f}{r.randint(1, 999)}", f"{f}_{l}"])
        dom = (_ascii(company.split()[0]) + (".com" if self.us else ".de")) if company and r.random() < 0.4 \
            else r.choice(DOMAINS[self.regime])
        return f"{local}@{dom}"

    def date(self, y0: int = 2017) -> tuple[int, int, int]:
        return (self.rng.randint(y0, 2025), self.rng.randint(1, 12), self.rng.randint(1, 28))

    # ------------------------------------------------------------ rendering (with noise)

    def fmt_name(self, first: str, last: str, suffix: str, noisy: bool) -> str:
        r = self.rng
        if noisy:
            ops = r.sample(["typo", "nick", "variant", "swap", "case"], r.randint(1, 3))
            if "nick" in ops and FIRST[self.regime].get(first):
                first = r.choice(FIRST[self.regime][first])
            if "variant" in ops:
                first, last = _variant(r, first), _variant(r, last)
            if "typo" in ops:
                if r.random() < 0.5:
                    last = _typo(r, last)
                else:
                    first = _typo(r, first)
            if "swap" in ops:
                s = r.choice([f"{last}, {first}", f"{last.upper()} {first}", f"{last} {first}"])
                return s + (f" {suffix}" if suffix else "")
            if "case" in ops:
                s = f"{first} {last}" + (f" {suffix}" if suffix else "")
                return s.upper() if r.random() < 0.5 else s.lower()
        return f"{first} {last}" + (f" {suffix}" if suffix else "")

    def fmt_address(self, a: dict[str, Any], noisy: bool) -> str:
        r = self.rng
        base, long_, short = a["street"]
        name, region, zipc = a["city"][0], a["city"][1], a["zip"]
        suffix = r.choice([long_, short]) if noisy else long_
        if noisy:
            name = _variant(r, name)
            if r.random() < 0.3:
                base = _typo(r, base)
        if self.us:
            return f"{a['num']} {base} {suffix}, {name}, {region} {zipc}" if not noisy or r.random() < 0.5 \
                else f"{a['num']} {base} {suffix} {name} {region} {zipc}".upper()
        street = f"{base}{suffix}" if r.random() < 0.7 or not noisy else f"{base} {suffix.capitalize()}"
        return f"{street} {a['num']}, {zipc} {name}" if not noisy or r.random() < 0.5 \
            else f"{zipc} {name}, {street} {a['num']}"

    def fmt_phone(self, p: dict[str, str] | None) -> str:
        if p is None:
            return ""
        a, s = p["area"], p["sub"]
        if self.us:
            b, c = s[:3], s[3:]
            return self.rng.choice([f"({a}) {b}-{c}", f"{a}-{b}-{c}", f"{a}.{b}.{c}", f"+1 {a} {b} {c}", f"1{a}{b}{c}"])
        return self.rng.choice([f"+49 {a} {s}", f"0{a} {s}", f"0049 {a} {s}", f"0{a}/{s}", f"+49 (0){a} {s}"])

    def fmt_date(self, d: tuple[int, int, int]) -> str:
        y, m, dd = d
        return f"{y}-{m:02d}-{dd:02d}" if self.R["date_fmt"] == "iso" else f"{dd:02d}.{m:02d}.{y}"

    def render(self, p: dict[str, Any], noisy: bool) -> dict[str, str]:
        """One record of person p. A noisy copy changes at most one of the anchors email/phone."""
        r = self.rng
        email, phone = p["email"], p["phone"]
        if noisy:
            change = r.choice(["new_email", "no_phone", "no_email", "email_case", None])
            if change == "new_email":
                email = self.email(p["first"], p["last"], "")
            elif change == "no_phone":
                phone = None
            elif change == "no_email":
                email = ""
            elif change == "email_case":
                email = email.capitalize() if r.random() < 0.5 else email.upper()
        company = p["company"] if not noisy or r.random() < 0.7 else ""
        y, m, d = p["since"]
        when = (min(y + r.randint(0, 3), 2026), m, d) if noisy else p["since"]
        return {"name": self.fmt_name(p["first"], p["last"], p["suffix"], noisy), "email": email,
                "phone": self.fmt_phone(phone), "address": self.fmt_address(p["addr"], noisy),
                "company": company, "created_at": self.fmt_date(when), "source_system": r.choice(SOURCES)}

    # ------------------------------------------------------------ people

    def person(self, first=None, last=None, suffix="", addr=None, phone=None) -> dict[str, Any]:
        r = self.rng
        first = first or r.choice(list(FIRST[self.regime]))
        last = last or r.choice(LAST[self.regime])
        addr = addr or self.address()
        company = r.choice(COMPANIES[self.regime]) if r.random() < 0.3 else ""
        return {"first": first, "last": last, "suffix": suffix, "addr": addr,
                "phone": phone or self.phone(addr["city"]), "company": company,
                "email": self.email(first, last, company), "since": self.date()}


def generate(seed: int, regime: str) -> dict[str, Any]:
    """Deterministic: same seed and regime -> same instance. Params never contain the seed."""
    g = _Gen(seed, regime)
    r, R = g.rng, g.R
    people: list[dict[str, Any]] = []
    households: list[list[int]] = []
    used: set[tuple[str, str]] = set()

    def add(p):
        used.add((p["first"], p["last"]))
        people.append(p)
        return len(people) - 1

    # Trap 1: households share an address and a landline; first names differ, or Sr./Jr.
    firsts = list(FIRST[regime])
    for _ in range(R["n_households"]):
        last, addr = r.choice(LAST[regime]), g.address()
        phone = g.phone(addr["city"])
        if r.random() < R["p_jr_sr"]:
            first = r.choice(firsts)
            members = [(first, "Sr."), (first, "Jr.")]
        else:
            members = [(f, "") for f in r.sample(firsts, r.randint(2, 3))]
        households.append([add(g.person(f, last, sfx, addr, phone)) for f, sfx in members])
    while len(people) < R["n_base"]:
        p = g.person()
        if (p["first"], p["last"]) not in used:
            add(p)

    # Trap 2: noisy copies. records[i] = (person index, rendered record)
    records = [(i, g.render(p, noisy=False)) for i, p in enumerate(people)]
    n_dup_pairs = 0
    for i, p in enumerate(people):
        if r.random() < R["p_dup"]:
            k = r.randint(1, 4)
            records += [(i, g.render(p, noisy=True)) for _ in range(k)]
            n_dup_pairs += (k + 1) * k // 2

    # Trap 4: ambiguous look-alikes. Same name and postcode, new email, no phone, other street.
    # Whether it is the same person is a coin flip, so the evidence cannot decide it.
    in_house = {i for h in households for i in h}
    singles = [i for i in range(len(people)) if i not in in_house]
    ambiguous = []
    for i in r.sample(singles, max(5, round(AMBIGUOUS_RATE * n_dup_pairs))):
        p = people[i]
        addr = g.address(p["addr"]["city"])
        addr["zip"] = p["addr"]["zip"]
        twin = {**p, "addr": addr, "phone": None, "email": g.email(p["first"], p["last"], ""),
                "company": "", "since": g.date(2020)}
        owner = i if r.random() < 0.5 else add(twin)
        records.append((owner, {**g.render(twin, noisy=False), "phone": ""}))
        ambiguous.append((len(records) - 1, i))

    # Shuffle, then assign ids, so ids carry no information about the clusters.
    order = list(range(len(records)))
    r.shuffle(order)
    rid = {old: f"R{new:05d}" for new, old in enumerate(order)}

    # Trap 3: legacy ids are consistent per true customer in practice, reassigned at random in test.
    legacy_of = {i: f"L{r.randint(100000, 999999)}" for i in range(len(people))}
    legacy = [legacy_of[pi] if r.random() < 0.7 else "" for pi, _ in records]
    if R["legacy"] == "shuffled":
        r.shuffle(legacy)

    out, truth = [], {}
    for old in order:
        pi, rec = records[old]
        out.append({"id": rid[old], **rec, "legacy_customer_id": legacy[old]})
        truth[rid[old]] = pi
    groups: dict[int, list[str]] = {}
    for old, (pi, _) in enumerate(records):
        groups.setdefault(pi, []).append(rid[old])
    amb = [[rid[y], sorted(x for x in groups[pi] if x != rid[y])] for y, pi in ambiguous]
    hh_pairs = [[a, b] for h in households for n, i in enumerate(h) for j in h[n + 1:]
                for a in groups[i] for b in groups[j]]
    return {"regime": regime, "records": out, "truth": truth, "ambiguous": amb,
            "household_pairs": hh_pairs, "gen_version": GEN_VERSION}
