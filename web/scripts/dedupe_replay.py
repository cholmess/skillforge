"""Write web/public/replays/dedupe/sample.json: 5 customers from one practice instance.

    uv run python web/scripts/dedupe_replay.py

Uses practice instance 0 (public seed) and the dry-run policy, never a test seed. The dedupe env
writes no replay files, so the Replays page reads this sample.
"""

import json
from collections import defaultdict
from pathlib import Path

from skillforge.config import load_config
from skillforge.envs.dedupe import api, generator, reference_policy
from skillforge.envs.dedupe.env import DedupeEnv

OUT = Path(__file__).resolve().parents[1] / "public" / "replays" / "dedupe" / "sample.json"
FIELDS = ("id", "name", "email", "phone", "address", "created_at")
PICK = (("Correct merge", 2), ("Wrong merge", 2), ("Flagged", 1))


def main() -> None:
    seed = load_config().experiment.practice_seed_base
    p = generator.generate(seed, "practice")
    by, truth = {r["id"]: r for r in p["records"]}, p["truth"]
    out = reference_policy.Policy().resolve(tuple(api.Record(**r) for r in DedupeEnv.solver_records(p)))
    groups = defaultdict(list)
    for rid, c in out["clusters"].items():
        groups[c].append(rid)
    found = {"Correct merge": [], "Wrong merge": [], "Flagged": [list(f) for f in out["flags"]]}
    for ids in groups.values():
        if 2 <= len(ids) <= 4:
            found["Correct merge" if len({truth[i] for i in ids}) == 1 else "Wrong merge"].append(sorted(ids))
    customers = []
    for decision, n in PICK:
        for ids in sorted(found[decision], key=lambda x: (-len(x), x))[:n]:
            letters = {t: chr(65 + k) for k, t in enumerate(dict.fromkeys(truth[i] for i in ids))}
            customers.append({"decision": decision, "n_true_customers": len(letters),
                              "rows": [{**{k: by[i][k] for k in FIELDS}, "true_customer": letters[truth[i]]} for i in ids]})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"instance_id": "dd-practice-00", "policy": "dry-run policy (hand-written, same in every arm)",
                               "customers": customers}, indent=1) + "\n")
    print("wrote", OUT, [c["decision"] for c in customers])


if __name__ == "__main__":
    main()
