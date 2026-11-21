"""Event-driven job-shop simulator.

Semantics (shared by policies, dispatching rules and replay):
  - a machine runs one operation at a time; an operation's block = setup + realized processing;
  - a breakdown pauses the running block, which resumes after the repair (time extends);
  - an idle machine that is up, with >= 1 candidate job, triggers `choose(state)`; machines are
    asked in index order at each event time; `None` leaves the machine idle until the next event;
  - if nothing can ever happen again while jobs remain and some machine was left idle by
    `None`, the run is invalid (the policy would idle forever).

The policy sees an immutable `api.SimState`: no realized times of running operations and no
future breakdowns.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from typing import Any, Callable

from skillforge.envs.jobshop import api

Choose = Callable[[api.SimState], Any]


class InvalidDecision(Exception):
    pass


def problem_from_params(params: dict[str, Any]) -> api.Problem:
    return api.Problem(
        n_machines=params["n_machines"],
        n_families=params["n_families"],
        jobs=tuple(api.JobSpec(id=j["id"], release=j["release"], due=j["due"], weight=j["weight"],
                               family=j["family"], ops=tuple(api.OpSpec(m, p) for m, p in j["ops"]))
                   for j in params["jobs"]),
        setup=tuple(tuple(tuple(r) for r in m) for m in params["setup"]),
    )


def finish_time(start: int, work: int, downs: list[tuple[int, int]]) -> int:
    """End of a block of `work` time units started at `start`, paused by breakdown windows."""
    t, rem = start, work
    for a, b in downs:
        if b <= t:
            continue
        if a >= t + rem:
            break
        if a > t:
            rem -= a - t
        t = max(t, b)
    return t + rem


def is_down(downs: list[tuple[int, int]], t: int) -> bool:
    return any(a <= t < b for a, b in downs)


@dataclass
class SimResult:
    weighted_tardiness: int
    completions: list[int]
    decisions: list[list[Any]]  # [time, machine, choice or None]
    schedule: list[dict[str, Any]] = field(default_factory=list)  # one per op: job, op, machine, start, end, setup


def run(params: dict[str, Any], scen: dict[str, Any], choose: Choose) -> SimResult:
    jobs = params["jobs"]
    M = params["n_machines"]
    setup = params["setup"]
    proc, downs = scen["proc"], [list(map(tuple, d)) for d in scen["downs"]]
    n = len(jobs)
    nxt = [0] * n                       # next op index to start
    running = [False] * n
    op_start = [[None] * len(j["ops"]) for j in jobs]
    op_end = [[None] * len(j["ops"]) for j in jobs]
    completed: list[int | None] = [None] * n
    m_job: list[int | None] = [None] * M
    m_since: list[int | None] = [None] * M
    m_end: list[int | None] = [None] * M
    m_op: list[int | None] = [None] * M
    m_fam: list[int | None] = [None] * M
    decisions: list[list[Any]] = []
    schedule: list[dict[str, Any]] = []
    t = 0

    def snapshot(m: int, cands: list[int]) -> api.SimState:
        js = tuple(
            api.JobStatus(
                id=j["id"], release=j["release"], due=j["due"], weight=j["weight"], family=j["family"],
                ops=tuple(api.OpStatus(mm, p, op_start[i][k], op_end[i][k]) for k, (mm, p) in enumerate(j["ops"])),
                next_op=nxt[i] if nxt[i] < len(j["ops"]) else None,
                running=running[i], completed=completed[i],
            ) for i, j in enumerate(jobs))
        ms = tuple(api.MachineStatus(id=k, running_job=m_job[k], running_since=m_since[k],
                                     down=is_down(downs[k], t), last_family=m_fam[k]) for k in range(M))
        return api.SimState(time=t, machine=m, candidates=tuple(cands), jobs=js, machines=ms)

    while any(c is None for c in completed):
        # 1. completions at t
        for k in range(M):
            if m_job[k] is not None and m_end[k] <= t:
                i, o = m_job[k], m_op[k]
                op_end[i][o] = m_end[k]
                running[i] = False
                if nxt[i] >= len(jobs[i]["ops"]):
                    completed[i] = m_end[k]
                m_job[k] = m_since[k] = m_end[k] = m_op[k] = None
        if all(c is not None for c in completed):
            break
        # 2. decisions, machines in index order
        idle_by_choice = False
        for k in range(M):
            if m_job[k] is not None or is_down(downs[k], t):
                continue
            cands = [i for i in range(n) if not running[i] and jobs[i]["release"] <= t
                     and nxt[i] < len(jobs[i]["ops"]) and jobs[i]["ops"][nxt[i]][0] == k]
            if not cands:
                continue
            raw = choose(snapshot(k, cands))
            if raw is None:
                decisions.append([t, k, None])
                idle_by_choice = True
                continue
            try:  # accept int-like ids (e.g. numpy integers), never bools or floats
                c = None if isinstance(raw, bool) else operator.index(raw)
            except TypeError:
                c = None
            if c not in cands:
                raise InvalidDecision(f"at time {t}, machine {k}: choose returned {raw!r}; "
                                      f"expected one of {cands} or None")
            decisions.append([t, k, c])
            o = nxt[c]
            fam = jobs[c]["family"]
            s = 0 if m_fam[k] is None else setup[k][m_fam[k]][fam]
            end = finish_time(t, s + proc[c][o], downs[k])
            op_start[c][o] = t
            nxt[c] += 1
            running[c] = True
            m_job[k], m_since[k], m_end[k], m_op[k], m_fam[k] = c, t, end, o, fam
            schedule.append({"job": c, "op": o, "machine": k, "start": t, "end": end, "setup": s})
        # 3. next event
        future = [jb["release"] for jb in jobs if jb["release"] > t]
        future += [e for e in m_end if e is not None]
        future += [b for k in range(M) for a, b in downs[k] if a <= t < b]
        future = [x for x in future if x > t]
        if not future:
            if idle_by_choice:
                raise InvalidDecision(f"at time {t} the policy left machines idle with nothing left to "
                                      "happen; unfinished jobs could never complete")
            raise RuntimeError("simulator stalled")  # pragma: no cover - would be a simulator bug
        t = min(future)

    wt = sum(j["weight"] * max(0, c - j["due"]) for j, c in zip(jobs, completed))
    return SimResult(weighted_tardiness=wt, completions=list(completed), decisions=decisions, schedule=schedule)


def replay(params: dict[str, Any], scen: dict[str, Any], decisions: list[list[Any]]) -> SimResult:
    """Re-run the recorded decisions in a clean simulator; any divergence is invalid."""
    it = iter(decisions)

    def choose(st: api.SimState):
        try:
            tt, m, c = next(it)
        except StopIteration:
            raise InvalidDecision("decision log ended early") from None
        if tt != st.time or m != st.machine:
            raise InvalidDecision(f"decision log diverged at time {st.time}, machine {st.machine}")
        return c

    res = run(params, scen, choose)
    if next(it, None) is not None:
        raise InvalidDecision("decision log has extra entries")
    return res
