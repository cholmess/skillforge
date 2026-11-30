from collections import namedtuple

try:
    from skillforge.envs.dedupe.api import Record as _Rec
except Exception:
    _Rec = None

_F = ("id", "name", "email", "phone", "address", "company", "created_at",
      "source_system", "legacy_customer_id")
_NT = namedtuple("Record", _F)


def _mk(i, name="", email="", phone="", address=""):
    vals = dict(id="T%03d" % i, name=name, email=email, phone=phone, address=address,
                company="", created_at="2024-03-1%d" % i, source_system="web",
                legacy_customer_id="")
    try:
        return _Rec(**vals)
    except Exception:
        return _NT(**vals)


def _parts(clusters):
    g = {}
    for k, v in clusters.items():
        g.setdefault(v, set()).add(k)
    return set(frozenset(s) for s in g.values())


def check(Policy, layout=None):
    msgs = []
    try:
        recs = (
            _mk(1, "Maria Keller", "maria.keller@example.org", "(503) 555-0142", "12 Oak Street, Portland, OR 97201"),
            _mk(2, "MARIA KELLER", "MARIA.KELLER@EXAMPLE.ORG", "+1 503 555 0142", "12 Oak St, Portland, OR 97201"),
            _mk(3, "Viktor Osei", "v.osei@example.net", "614-555-0199", "880 Pine Road, Columbus, OH 43004"),
            _mk(4, "Dana Whitfield"),
            _mk(5, "Lionel Okafor"),
        )
        ids = set(r.id for r in recs)
        out = Policy().resolve(recs)
        cl = dict(out["clusters"])
        fl = list(out["flags"])
        if set(cl) != ids:
            msgs.append("clusters must map every record id exactly once (missing or unknown ids found)")
        for f in fl:
            f = tuple(f)
            if len(f) != 2 or f[0] == f[1] or f[0] not in ids or f[1] not in ids:
                msgs.append("malformed flag %r: a flag is a pair of two different existing record ids" % (f,))
                break
        if len(fl) > len(recs):
            msgs.append("more flags than records on a tiny export: flag rule is far too wide")
        if cl.get("T001") != cl.get("T002"):
            msgs.append("obvious duplicate not merged (same email in other case, same phone in other format, same name)")
        if len(set(cl.get(i) for i in ("T001", "T003", "T004", "T005"))) < 4:
            msgs.append("unrelated people merged; if the name-only records T004/T005 are together you match on empty fields")
        out2 = Policy().resolve(tuple(reversed(recs)))
        if _parts(dict(out2["clusters"])) != _parts(cl):
            msgs.append("clusters change with record order: sort records by id and merge in a deterministic order")
    except Exception as e:
        msgs.append("policy raised or returned a malformed result on a 5-record synthetic export: %r" % (e,))
    return msgs
