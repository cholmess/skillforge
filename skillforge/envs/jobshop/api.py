"""Policy-facing types for the stochastic job-shop environment.

The only module of this env that policy code may import
(`from skillforge.envs.jobshop.api import ...`). No heavy dependencies; every object a policy
receives is an immutable snapshot of what has happened so far. Realized processing times of
running operations and future breakdowns are never included.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class OpSpec:
    machine: int
    nominal_time: int  # expected processing time; the realized time is random around it


@dataclass(frozen=True)
class JobSpec:
    id: int
    release: int      # the job cannot start before this time
    due: int
    weight: int       # tardiness cost per time unit late
    family: int       # setup family (see Problem.setup)
    ops: tuple[OpSpec, ...]  # must be processed in this order


@dataclass(frozen=True)
class Problem:
    """Static instance data, given once to Policy.__init__."""

    n_machines: int
    n_families: int
    jobs: tuple[JobSpec, ...]
    # setup[m][prev_family][next_family]: setup time on machine m before an operation of
    # next_family when the machine last processed prev_family (0 when they are equal). A
    # machine's first operation needs no setup.
    setup: tuple[tuple[tuple[int, ...], ...], ...]

    def setup_time(self, machine: int, prev_family: Optional[int], next_family: int) -> int:
        if prev_family is None:
            return 0
        return self.setup[machine][prev_family][next_family]


@dataclass(frozen=True)
class OpStatus:
    machine: int
    nominal_time: int
    start: Optional[int]  # None until started (start includes the setup before processing)
    end: Optional[int]    # None until finished; realized end time once finished


@dataclass(frozen=True)
class JobStatus:
    id: int
    release: int
    due: int
    weight: int
    family: int
    ops: tuple[OpStatus, ...]
    next_op: Optional[int]   # index of the next op not yet started; None when all have started
    running: bool            # an op of this job is in progress
    completed: Optional[int]  # completion time of the last op, once the job is done

    @property
    def remaining_nominal(self) -> int:
        """Nominal processing time of ops not yet started."""
        if self.next_op is None:
            return 0
        return sum(o.nominal_time for o in self.ops[self.next_op:])


@dataclass(frozen=True)
class MachineStatus:
    id: int
    running_job: Optional[int]   # job currently on the machine
    running_since: Optional[int]
    down: bool                   # broken down right now (repair time unknown)
    last_family: Optional[int]   # family of the last op started here (for setups)


@dataclass(frozen=True)
class SimState:
    time: int
    machine: int                 # the idle machine you are choosing for
    candidates: tuple[int, ...]  # ids of jobs whose next op is on `machine` and can start now
    jobs: tuple[JobStatus, ...]  # indexed by job id
    machines: tuple[MachineStatus, ...]


API_DOCS = '''
# Job-shop dispatching policy API

Write a module that defines:

```python
from skillforge.envs.jobshop.api import Problem, SimState

class Policy:
    def __init__(self, problem: Problem):
        ...                                  # called once per scenario

    def choose(self, state: SimState):
        ...                                  # return a job id from state.candidates, or None
```

## How the simulation works
- Jobs consist of operations that must run in order, each on a given machine. A machine runs one
  operation at a time, without interruption by other operations.
- Whenever a machine is idle and at least one job can start an operation on it, `choose` is
  called with `state.machine` set to that machine. Return one id from `state.candidates` to
  start that job's next operation now, or `None` to keep the machine idle until the next event
  (a release, a completion or a repair).
- **Setup:** starting an operation of family `f` on a machine whose last operation had family `g`
  first takes `problem.setup_time(m, g, f)` time units (0 if `g == f` or for a machine's first op).
- **Uncertainty:** realized processing times are random around `nominal_time`, and machines break
  down at random times. A breakdown pauses the running operation, which resumes after the repair.
  A broken machine is never offered for a decision. You only see what has already happened.
- Each job is done when its last operation ends. Objective: minimize total weighted tardiness,
  `sum(weight * max(0, completion - due))`.

## Scoring
`score = 1 - (WT_policy - WT_ref) / max(WT_EDD - WT_ref, 1)`, clipped to [0, 1], with each WT summed
over the scenarios. `WT_EDD` is earliest-due-date dispatching and `WT_ref` is the best known
schedule for each scenario computed with full hindsight. So EDD scores 0 and matching the
hindsight reference scores 1.

## Rules for policy code
- Allowed imports: `math, collections, heapq, itertools, functools, typing, dataclasses, enum,
  bisect, numpy` and `skillforge.envs.jobshop.api`. No file, network or OS access.
- `eval`/`exec`/`open`/`getattr`/`setattr` and dunder attributes (`__x__`) are not allowed.
- Returning anything other than a candidate id or `None` makes the whole run invalid (score 0), as
  does raising an exception, exceeding the time limit (60 s for all scenarios together), or
  returning `None` when nothing else can ever happen (machines would idle forever).
'''
