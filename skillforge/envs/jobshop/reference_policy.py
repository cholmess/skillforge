"""ATCS as a standalone Policy module (the dry-run policy). Same logic as rules.ATCS."""

import math

from skillforge.envs.jobshop.api import Problem, SimState


class Policy:
    K1, K2 = 2.0, 0.5

    def __init__(self, problem: Problem):
        self.p = problem
        ps = [o.nominal_time for j in problem.jobs for o in j.ops]
        self.pbar = sum(ps) / len(ps)
        ss = [x for m in problem.setup for r in m for x in r if x > 0]
        self.sbar = (sum(ss) / len(ss)) if ss else 1.0

    def choose(self, st: SimState):
        best, best_key = None, None
        for j in st.candidates:
            js = st.jobs[j]
            p = js.ops[js.next_op].nominal_time
            slack = max(0.0, js.due - st.time - js.remaining_nominal)
            s = self.p.setup_time(st.machine, st.machines[st.machine].last_family, js.family)
            prio = (js.weight / p) * math.exp(-slack / (self.K1 * self.pbar)) * math.exp(-s / (self.K2 * self.sbar))
            key = (-prio, j)
            if best_key is None or key < best_key:
                best, best_key = j, key
        return best
