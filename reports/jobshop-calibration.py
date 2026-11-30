"""Calibrate job-shop's correct_threshold: score the classic rules on practice instances and on
test-regime instances drawn from PUBLIC stand-in seeds (never the hidden test seeds).

    cd <repo> && uv run python <this file> <repo> <out.json>
"""

import inspect
import json
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor

REPO, OUT = sys.argv[1], sys.argv[2]
sys.path.insert(0, REPO)

N_STANDIN = 10
STANDIN_BASE = 7_000_000  # public stand-ins; freeze draws the real test seeds at random
RULE_ORDER = ["ATCS", "EDD", "SPT", "WSPT"]  # ATCS first: it fills the reference cache


SIMPLE_KEYS = {  # same keys as rules.EDD / SPT / WSPT
    "EDD": "st.jobs[j].due",
    "SPT": "st.jobs[j].ops[st.jobs[j].next_op].nominal_time",
    "WSPT": "st.jobs[j].ops[st.jobs[j].next_op].nominal_time / st.jobs[j].weight",
}


def rule_code(name: str) -> str:
    if name == "ATCS":
        from skillforge.envs.jobshop import reference_policy

        return inspect.getsource(reference_policy)
    return ("class Policy:\n"
            "    def __init__(self, problem):\n        self.p = problem\n\n"
            "    def choose(self, st):\n"
            f"        return min(st.candidates, key=lambda j: ({SIMPLE_KEYS[name]}, j))\n")


def score_instance(job):
    split, idx = job
    from skillforge.config import load_config
    from skillforge.envs import make_env
    from skillforge.harness.run_practice import practice_eval_seed
    from skillforge.harness.runner import public_seed

    cfg = load_config(f"{REPO}/config.pilot.yaml")
    env = make_env("jobshop", cfg)
    if split == "practice":
        inst = env.practice_instances()[idx]
        seed = practice_eval_seed(inst.instance_id)
    else:
        inst = env.test_instances([STANDIN_BASE + idx])[0]
        inst = type(inst)(env=inst.env, instance_id=f"standin-{idx:02d}", split="test", params=inst.params)
        seed = public_seed("calib-eval", inst.instance_id)
    out = {"split": split, "instance": inst.instance_id}
    for name in RULE_ORDER:
        r = env.evaluate(rule_code(name), inst, seed, record=False)
        out[name] = r.score if r.valid else None
        if not r.valid:
            out[name + "_error"] = (r.error or "")[-300:]
    return out


if __name__ == "__main__":
    jobs = [("practice", i) for i in range(10)] + [("standin", i) for i in range(N_STANDIN)]
    with ProcessPoolExecutor(10) as ex:
        rows = list(ex.map(score_instance, jobs))
    json.dump(rows, open(OUT, "w"), indent=1)
    for split in ("practice", "standin"):
        print(f"\n== {split}")
        sub = [r for r in rows if r["split"] == split]
        for r in sub:
            print(r["instance"], " ".join(f"{n}={r[n]:.3f}" if r[n] is not None else f"{n}=INVALID" for n in RULE_ORDER))
        for n in RULE_ORDER:
            v = sorted(r[n] for r in sub if r[n] is not None)
            print(f"{n}: median {statistics.median(v):.3f}  values {[round(x, 2) for x in v]}")
