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


def first_sim(a, b):
    a, b = NICK.get(a, a), NICK.get(b, b)
    return 1.0 if a == b else dice(a, b)


class Policy:
    def prep(self, r):
        raw = r.name.lower().translate(FOLD).split()
        suffix = next((t for t in raw if t in SUFFIXES), "")
        toks = [norm(t) for t in raw if t not in SUFFIXES]
        if "," in r.name or (r.name.split()[0].isupper() and not r.name.isupper()):
            toks = toks[1:] + toks[:1]                       # "Last, First" or "LAST First"
        digits = "".join(c for c in r.phone if c.isdigit())
        addr = [STREET.get(t, t) for t in norm(r.address).split()]
        zips = [t for t in addr if t.isdigit() and len(t) == 5]
        return {"first": toks[0] if toks else "", "last": " ".join(toks[1:]), "suffix": suffix,
                "email": r.email.strip().lower(), "phone": digits[-7:] if len(digits) >= 7 else "",
                "addr": " ".join(sorted(addr)), "zip": zips[0] if zips else "", "toks": toks}

    def compare(self, a, b):
        """'merge', 'flag' or None."""
        straight = first_sim(a["first"], b["first"]) + dice(a["last"], b["last"])
        crossed = first_sim(a["first"], b["last"]) + dice(a["last"], b["first"])
        if crossed > straight:
            fn, ln = first_sim(a["first"], b["last"]), dice(a["last"], b["first"])
        else:
            fn, ln = first_sim(a["first"], b["first"]), dice(a["last"], b["last"])
        email = a["email"] and a["email"] == b["email"]
        phone = a["phone"] and a["phone"] == b["phone"]
        addr = dice(a["addr"], b["addr"])
        if a["suffix"] != b["suffix"] and a["suffix"] and b["suffix"]:
            return None                                       # Sr. and Jr.
        if fn < 0.5 and ln > 0.7 and (phone or addr > 0.7):
            return None                                       # household
        if email and fn >= 0.5:
            return "merge"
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

        seen, flags = set(), []
        for members in blocks.values():
            if len(members) > 300:                            # ponytail: skip giant blocks
                continue
            for n, i in enumerate(members):
                for j in members[n + 1:]:
                    if (i, j) in seen:
                        continue
                    seen.add((i, j))
                    v = self.compare(P[i], P[j])
                    if v == "merge":
                        parent[find(i)] = find(j)
                    elif v == "flag":
                        flags.append((records[i].id, records[j].id))
        clusters = {r.id: find(i) for i, r in enumerate(records)}
        flags = [f for f in flags if clusters[f[0]] != clusters[f[1]]]
        return {"clusters": clusters, "flags": flags}
