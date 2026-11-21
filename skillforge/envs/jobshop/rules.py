"""Classic dispatching rules, written against the public policy API.

Used as baselines (EDD defines the score's zero point), to seed and bound the reference
(WT_ref = min(CP-SAT, best rule)), and ATCS as the dry-run policy. Never shown to any arm,
teacher or mentor.
"""

from __future__ import annotations

import math

from skillforge.envs.jobshop.api import Problem, SimState


class _Rule:
    def __init__(self, problem: Problem):
        self.p = problem

    def _next_nominal(self, st: SimState, j: int) -> int:
        js = st.jobs[j]
        return js.ops[js.next_op].nominal_time

    def choose(self, st: SimState):
        return min(st.candidates, key=lambda j: (self.key(st, j), j))


class EDD(_Rule):
    def key(self, st, j):
        return st.jobs[j].due


class SPT(_Rule):
    def key(self, st, j):
        return self._next_nominal(st, j)


class WSPT(_Rule):
    def key(self, st, j):
        return self._next_nominal(st, j) / st.jobs[j].weight


class ATCS(_Rule):
    """Apparent Tardiness Cost with Setups (Lee, Bhaskaran & Pinedo 1997), on nominal times."""

    K1, K2 = 2.0, 0.5

    def __init__(self, problem: Problem):
        super().__init__(problem)
        ps = [o.nominal_time for j in problem.jobs for o in j.ops]
        self.pbar = sum(ps) / len(ps)
        ss = [x for m in problem.setup for r in m for x in r if x > 0]
        self.sbar = (sum(ss) / len(ss)) if ss else 1.0

    def key(self, st, j):
        js = st.jobs[j]
        p = self._next_nominal(st, j)
        # slack: due date minus now minus all remaining nominal work of the job
        slack = max(0.0, js.due - st.time - js.remaining_nominal)
        s = self.p.setup_time(st.machine, st.machines[st.machine].last_family, js.family)
        prio = (js.weight / p) * math.exp(-slack / (self.K1 * self.pbar)) * math.exp(-s / (self.K2 * self.sbar))
        return -prio


RULES = {"EDD": EDD, "SPT": SPT, "WSPT": WSPT, "ATCS": ATCS}
