"""Blocking + rule-based matcher as a standalone Policy module (the dry-run policy).

Never shown to the arms, the teacher or the mentor. Uses only the default allowed imports.
"""

from collections import defaultdict

from skillforge.envs.dedupe.api import Record

FOLD = str.maketrans({"á": "a", "à": "a", "é": "e", "è": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n",
                      "ä": "a", "ö": "o", "ü": "u", "ß": "ss", "ç": "c", "'": "", ".": " ", ",": " ",
                      "-": " ", "/": " ", "(": " ", ")": " "})
SOUNDS = (("ue", "u"), ("oe", "o"), ("ae", "a"), ("w", "v"), ("ks", "x"), ("y", "i"), ("j", "i"),
          ("ph", "f"), ("ff", "v"), ("th", "t"))
NICK = {"bob": "robert", "rob": "robert", "bill": "william", "will": "william", "liz": "elizabeth",
        "beth": "elizabeth", "kate": "katherine", "kathy": "katherine", "mike": "michael",
        "jim": "james", "jimmy": "james", "jen": "jennifer", "jenny": "jennifer", "rick": "richard",
        "dick": "richard", "peggy": "margaret", "maggie": "margaret", "tom": "thomas",
        "chris": "christopher", "pat": "patricia", "trish": "patricia", "dan": "daniel",
        "danny": "daniel", "sue": "susan", "joe": "joseph", "tony": "anthony", "steve": "steven",
        "debbie": "deborah", "ed": "edward", "eddie": "edward", "sam": "samantha", "pepe": "jose",
        "sasha": "aleksandr", "dima": "dmitri", "kolya": "nikolai", "katya": "iekaterina",
        "misha": "mikhail", "lena": "ielena", "seryozha": "sergei", "natasha": "natalia",
        "vanya": "ivan", "sveta": "svetlana", "tanya": "tatiana", "andryusha": "andrei",
        "kathi": "katharina", "matze": "matthias", "tobi": "tobias"}
SUFFIXES = {"jr", "sr"}
INBOXES = ("info", "office", "contact", "sales", "kontakt", "service", "team", "mail", "hello")
RECYCLE_YEARS = 5   # same phone, created this many years apart: the number changed hands
STREET = {"street": "st", "avenue": "ave", "av": "ave", "road": "rd", "boulevard": "blvd",
          "strasse": "str", "strase": "str", "stra": "str", "platz": "pl"}


def norm(s):
    s = s.lower().translate(FOLD)
    for a, b in SOUNDS:
        s = s.replace(a, b)
    return s


def bigrams(s):
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def dice(a, b):
    if a == b:
        return 1.0
    x, y = bigrams(a), bigrams(b)
    return 2 * len(x & y) / (len(x) + len(y))


class Policy:
    def __init__(self, *_):
        # The harness's mock validators (dry runs) build the policy as Policy(arg). Real
        # policies take no argument (see api_docs).
        pass

    def prep(self, r):
        raw = r.name.lower().translate(FOLD).split()
        suffix = next((t for t in raw if t in SUFFIXES), "")
        # Nicknames first: norm() would turn "sue" into "su" and "kolya" into "kolia".
        toks = [norm(NICK.get(t, t)) for t in raw if t not in SUFFIXES]
        if "," in r.name or (r.name.split()[0].isupper() and not r.name.isupper()):
            toks = toks[1:] + toks[:1]                       # "Last, First" or "LAST First"
        digits = "".join(c for c in r.phone if c.isdigit())
        addr = [STREET.get(t, t) for t in norm(r.address).split()]
        zips = [t for t in addr if t.isdigit() and len(t) == 5]
        email = r.email.strip().lower()
        if email.split("@")[0].rstrip("0123456789") in INBOXES:
            email = ""                                        # shared inbox: says nothing about the person
        year = next((int(t) for t in r.created_at.replace(".", "-").split("-") if len(t) == 4), 0)
        return {"first": toks[0] if toks else "", "last": " ".join(toks[1:]), "suffix": suffix,
                "email": email, "phone": digits[-7:] if len(digits) >= 7 else "", "year": year,
                "addr": " ".join(sorted(addr)), "zip": zips[0] if zips else "", "toks": toks}

    def compare(self, a, b):
        """'strong' (email), 'merge', 'flag', 'cannot' (known to be different people) or None."""
        straight = dice(a["first"], b["first"]) + dice(a["last"], b["last"])
        crossed = dice(a["first"], b["last"]) + dice(a["last"], b["first"])
        if crossed > straight:
            fn, ln = dice(a["first"], b["last"]), dice(a["last"], b["first"])
        else:
            fn, ln = dice(a["first"], b["first"]), dice(a["last"], b["last"])
        email = a["email"] and a["email"] == b["email"]
        phone = a["phone"] and a["phone"] == b["phone"]
        addr = dice(a["addr"], b["addr"])
        if a["suffix"] != b["suffix"] and a["suffix"] and b["suffix"]:
            return "cannot"                                   # Sr. and Jr.
        if fn < 0.5 and ln > 0.7 and (phone or addr > 0.7):
            return "cannot"                                   # household
        x, y = sorted((a["first"], b["first"]), key=len)
        if x != y and len(x) > 2 and y.startswith(x) and ln > 0.7:
            return "cannot"                                   # Daniel / Daniela: relatives, not a typo
        if email and fn >= 0.5:
            return "strong"                                   # also covers a changed surname
        if phone and addr < 0.9 and abs(a["year"] - b["year"]) >= RECYCLE_YEARS:
            return "cannot"                                   # recycled number
        if ln >= 0.7 and fn >= 0.6 and (phone or addr >= 0.6):
            return "merge"
        if ln >= 0.9 and fn >= 0.9 and a["zip"] and a["zip"] == b["zip"] and not phone and not email:
            return "flag"
        return None

    def resolve(self, records):
        P = [self.prep(r) for r in records]
        blocks = defaultdict(list)
        for i, p in enumerate(P):
            keys = {"e" + p["email"], "p" + p["phone"], "z" + p["zip"]} | {"n" + t[:3] for t in p["toks"]}
            for k in keys:
                if len(k) > 2:
                    blocks[k].append(i)
        parent = list(range(len(P)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        seen, flags, edges = set(), [], []
        for members in blocks.values():
            if len(members) > 300:                            # ponytail: skip giant blocks
                continue
            for n, i in enumerate(members):
                for j in members[n + 1:]:
                    if (i, j) in seen:
                        continue
                    seen.add((i, j))
                    v = self.compare(P[i], P[j])
                    if v in ("strong", "merge"):
                        edges.append((v != "strong", i, j))
                    elif v == "flag":
                        flags.append((records[i].id, records[j].id))
        # Email links first. A link is dropped when it would put two records that cannot be the
        # same person into one cluster (A-B by email, B-C by phone, A and C are relatives).
        group = {i: [i] for i in range(len(P))}
        for _, i, j in sorted(edges):
            a, b = find(i), find(j)
            if a == b or any(self.compare(P[x], P[y]) == "cannot" for x in group[a] for y in group[b]):
                continue
            parent[a] = b
            group[b] += group.pop(a)
        clusters = {r.id: find(i) for i, r in enumerate(records)}
        flags = [f for f in flags if clusters[f[0]] != clusters[f[1]]]
        return {"clusters": clusters, "flags": flags}
