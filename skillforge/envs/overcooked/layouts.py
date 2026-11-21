"""Procedural layout generator and validator, biased toward coordination-heavy structure.

Families
  corridor        two rooms joined by a 1-wide corridor; onions on one side, pots on the other.
                  Both agents can do everything, but must share the corridor (deadlock risk:
                  the greedy partner never yields).
  ring            1-wide ring around a counter island (two ways round).
  split           a counter wall divides the map. The policy's side has onions and dishes; the
                  partner's side has pots and serving. Every soup needs handoffs over the wall,
                  and only the policy can give (the greedy partner never puts items down).
  split_narrow    split with a thick wall and only 1-2 handoff slots.          (test only)
  split_corridor  split where the policy's side is a 1-wide corridor.           (test only)
  corridor_long   corridor with a longer, bent passage.                         (test only)

Practice uses corridor/ring/split; test uses the three test-only families, so the test set is
structurally distinct and has more forced handoffs.

Validation (both must pass):
  structural  border closed; exactly players 1 and 2; O, D, P, S present; the pipeline is
              reachable given that only the policy can hand items over a wall; grid differs
              from every package layout.
  empirical   the reference policy + the fixed partner deliver >= 1 soup over 3 seeds.
"""

from __future__ import annotations

import hashlib
import random
from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

Grid = tuple[str, ...]
Cell = tuple[int, int]

PRACTICE_FAMILIES = ["corridor", "ring", "split", "corridor", "ring", "split", "corridor", "ring"]
TEST_FAMILIES = ["split_narrow", "split_corridor", "corridor_long", "split_narrow", "split_corridor",
                 "split_narrow", "corridor_long", "split_corridor", "split_narrow", "corridor_long"]
PACKAGE_LAYOUTS = ["cramped_room", "asymmetric_advantages", "coordination_ring",
                   "counter_circuit_o_1order", "forced_coordination"]

DIRS = ((0, -1), (0, 1), (1, 0), (-1, 0))


def derive_seed(*parts: Any) -> int:
    h = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16) % (2**31 - 1)


# ---------------------------------------------------------------- grid helpers


class _G:
    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.c = [["X" if x in (0, w - 1) or y in (0, h - 1) else " " for x in range(w)] for y in range(h)]

    def floor(self) -> set[Cell]:
        return {(x, y) for y in range(self.h) for x in range(self.w) if self.c[y][x] == " "}

    def nbrs(self, cell: Cell) -> list[Cell]:
        x, y = cell
        return [(x + dx, y + dy) for dx, dy in DIRS if 0 <= x + dx < self.w and 0 <= y + dy < self.h]

    def adjacent_x(self, region: set[Cell], exclude: set[Cell] = frozenset()) -> list[Cell]:
        """Counter cells next to `region` (candidate station spots)."""
        out = set()
        for cell in region:
            for n in self.nbrs(cell):
                if self.c[n[1]][n[0]] == "X" and n not in exclude:
                    out.add(n)
        return sorted(out)

    def place(self, rng: random.Random, ch: str, region: set[Cell], k: int = 1, exclude: set[Cell] = frozenset()) -> None:
        cands = [p for p in self.adjacent_x(region, exclude) if not self._corner(p)]
        rng.shuffle(cands)
        if len(cands) < k:
            raise ValueError("no room for station")
        for x, y in cands[:k]:
            self.c[y][x] = ch

    def _corner(self, p: Cell) -> bool:
        x, y = p
        return x in (0, self.w - 1) and y in (0, self.h - 1)

    def put_player(self, rng: random.Random, ch: str, region: set[Cell]) -> None:
        free = sorted(p for p in region if self.c[p[1]][p[0]] == " ")
        x, y = rng.choice(free)
        self.c[y][x] = ch

    def connected(self, cells: set[Cell]) -> bool:
        if not cells:
            return False
        start = next(iter(cells))
        seen = {start}
        q = deque([start])
        while q:
            for n in self.nbrs(q.popleft()):
                if n in cells and n not in seen:
                    seen.add(n)
                    q.append(n)
        return seen == cells

    def add_obstacles(self, rng: random.Random, region: set[Cell], n: int, keep: set[Cell] = frozenset()) -> set[Cell]:
        region = set(region)
        for _ in range(n * 4):
            if n <= 0:
                break
            p = rng.choice(sorted(region))
            if p in keep or len(region) <= 4:
                continue
            if self.connected(region - {p}):
                region.discard(p)
                self.c[p[1]][p[0]] = "X"
                n -= 1
        return region

    def mirror(self) -> None:
        self.c = [row[::-1] for row in self.c]

    def grid(self) -> Grid:
        return tuple("".join(r) for r in self.c)


# ---------------------------------------------------------------- families


def _corridor(rng: random.Random, long: bool = False) -> Grid:
    w = rng.randint(11, 13) if long else rng.randint(9, 11)
    h = rng.randint(5, 7)
    g = _G(w, h)
    a = rng.randint(2, 3)  # room A: x in 1..a
    b = w - 1 - rng.randint(2, 3)  # room B: x in b..w-2
    rows = range(1, h - 1)
    if long:
        r1, r2 = rng.sample(list(rows), 2)
        bend = rng.randint(a + 2, b - 2)
        path = {(x, r1) for x in range(a + 1, bend + 1)} | {(bend, y) for y in range(min(r1, r2), max(r1, r2) + 1)} \
            | {(x, r2) for x in range(bend, b)}
    else:
        r = rng.choice(list(rows))
        path = {(x, r) for x in range(a + 1, b)}
    for y in rows:
        for x in range(a + 1, b):
            if (x, y) not in path:
                g.c[y][x] = "X"
    room_a = {(x, y) for x in range(1, a + 1) for y in rows}
    room_b = {(x, y) for x in range(b, w - 1) for y in rows}
    middle = {(x, y) for x in range(a + 1, b) for y in range(h)}
    g.place(rng, "O", room_a, exclude=middle)
    g.place(rng, "P", room_b, k=rng.randint(1, 2), exclude=middle)
    g.place(rng, "S", room_b, exclude=middle)
    g.place(rng, "D", rng.choice([room_a, room_b]), exclude=middle)
    rooms = [room_a, room_b]
    rng.shuffle(rooms)
    g.put_player(rng, "1", rooms[0])
    g.put_player(rng, "2", rooms[1] if rng.random() < 0.7 else rooms[0])
    if rng.random() < 0.5:
        g.mirror()
    return g.grid()


def _ring(rng: random.Random) -> Grid:
    w, h = rng.randint(7, 9), rng.randint(5, 7)
    g = _G(w, h)
    for y in range(2, h - 2):
        for x in range(2, w - 2):
            g.c[y][x] = "X"
    ring = g.floor()
    g.place(rng, "O", ring, k=rng.randint(1, 2))
    g.place(rng, "D", ring)
    g.place(rng, "P", ring, k=rng.randint(1, 2))
    g.place(rng, "S", ring)
    g.put_player(rng, "1", ring)
    g.put_player(rng, "2", ring)
    return g.grid()


def _split(rng: random.Random, variant: str = "plain") -> Grid:
    if variant == "corridor":
        w, h, d = rng.randint(7, 9), rng.randint(6, 7), 2  # giver side is the 1-wide column x=1
    elif variant == "narrow":
        w, h = rng.randint(8, 10), rng.randint(5, 7)
        d = rng.randint(3, w - 5)
    else:
        w, h = rng.randint(7, 9), rng.randint(5, 7)
        d = rng.randint(3, w - 4)
    g = _G(w, h)
    rows = list(range(1, h - 1))
    for y in rows:
        g.c[y][d] = "X"
    taker_x0 = d + 1
    if variant == "narrow":
        slots = set(rng.sample(rows, rng.randint(1, 2)))
        for y in rows:
            if y not in slots:
                g.c[y][d + 1] = "X"  # thicken the wall except at the handoff slots
    giver = {(x, y) for x in range(1, d) for y in rows}
    taker = {(x, y) for x in range(taker_x0, w - 1) for y in rows if g.c[y][x] == " "}
    if variant != "corridor":
        giver = g.add_obstacles(rng, giver, rng.randint(0, 2))
    taker = g.add_obstacles(rng, taker, rng.randint(0, 2),
                            keep={(d + 1, y) for y in rows})
    wall = {(d, y) for y in range(h)} | {(d + 1, y) for y in range(h)}
    g.place(rng, "O", giver, k=rng.randint(1, 2), exclude=wall)
    g.place(rng, "D", giver, exclude=wall)
    g.place(rng, "P", taker, k=rng.randint(1, 2), exclude=wall)
    g.place(rng, "S", taker, exclude=wall)
    g.put_player(rng, "1", giver)
    g.put_player(rng, "2", taker)
    if rng.random() < 0.5:
        g.mirror()
    return g.grid()


FAMILIES: dict[str, Callable[[random.Random], Grid]] = {
    "corridor": _corridor,
    "ring": _ring,
    "split": lambda r: _split(r, "plain"),
    "split_narrow": lambda r: _split(r, "narrow"),
    "split_corridor": lambda r: _split(r, "corridor"),
    "corridor_long": lambda r: _corridor(r, long=True),
}


# ---------------------------------------------------------------- validation


def _walkable(grid: Grid) -> set[Cell]:
    return {(x, y) for y, row in enumerate(grid) for x, c in enumerate(row) if c == " " or c.isdigit()}


def _region(grid: Grid, start: Cell) -> set[Cell]:
    walk = _walkable(grid)
    seen = {start}
    q = deque([start])
    while q:
        x, y = q.popleft()
        for dx, dy in DIRS:
            n = (x + dx, y + dy)
            if n in walk and n not in seen:
                seen.add(n)
                q.append(n)
    return seen


def _find(grid: Grid, ch: str) -> list[Cell]:
    return [(x, y) for y, row in enumerate(grid) for x, c in enumerate(row) if c == ch]


def _touches(cell: Cell, region: set[Cell]) -> bool:
    return any((cell[0] + dx, cell[1] + dy) in region for dx, dy in DIRS)


def structural_check(grid: Grid) -> tuple[bool, str, dict[str, Any]]:
    h, w = len(grid), len(grid[0])
    if any(len(r) != w for r in grid):
        return False, "ragged rows", {}
    for y, row in enumerate(grid):
        for x, c in enumerate(row):
            if (x in (0, w - 1) or y in (0, h - 1)) and (c == " " or c.isdigit()):
                return False, "open border", {}
    p1, p2 = _find(grid, "1"), _find(grid, "2")
    if len(p1) != 1 or len(p2) != 1 or any(c.isdigit() and c not in "12" for r in grid for c in r):
        return False, "need exactly players 1 and 2", {}
    if any(not _find(grid, ch) for ch in "ODPS") or _find(grid, "T"):
        return False, "need O, D, P, S and no tomatoes", {}
    r0, r1 = _region(grid, p1[0]), _region(grid, p2[0])

    def reach(ch: str, region: set[Cell]) -> bool:
        return any(_touches(c, region) for c in _find(grid, ch))

    split = r0 != r1
    shared = [c for c in _find(grid, "X") if _touches(c, r0) and _touches(c, r1)] if split else []
    if not split:
        if not all(reach(ch, r0) for ch in "ODPS"):
            return False, "pipeline not reachable", {}
    else:
        # the greedy partner never gives, so it must be able to cook and serve itself
        if not (reach("P", r1) and reach("S", r1)):
            return False, "partner side lacks pot or serving (partner cannot hand items over)", {}
        for ch in "OD":
            if not reach(ch, r1) and not (reach(ch, r0) and shared):
                return False, f"{ch} unreachable for the partner even via handoff", {}
    walk = _walkable(grid)
    narrow = sum(1 for c in walk if sum((c[0] + dx, c[1] + dy) in walk for dx, dy in DIRS) <= 2)
    feats = {
        "split": split,
        "shared_counters": len(shared),
        "narrow_cells": narrow,
        "walkable": len(walk),
        "pots": len(_find(grid, "P")),
        "size": [w, h],
    }
    return True, "ok", feats


@lru_cache(maxsize=1)
def package_grids() -> dict[str, Grid]:
    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        from overcooked_ai_py.utils import read_layout_dict
    out = {}
    for name in PACKAGE_LAYOUTS:
        d = read_layout_dict(name)
        out[name] = tuple(r.strip() for r in d["grid"].strip().split("\n"))
    return out


def _swap_players(grid: Grid) -> Grid:
    return tuple(r.replace("1", "#").replace("2", "1").replace("#", "2") for r in grid)


def reference_soups(grid: Grid, horizon: int, seeds: list[int]) -> list[int]:
    """Run the trusted reference policy in-process (no sandbox needed for our own code)."""
    from skillforge.envs.overcooked import sim

    mod = _reference_module()
    layout = sim.make_layout(grid)
    out = []
    for s in seeds:
        pol = mod.Policy(layout)
        res = sim.run_episode(grid, horizon, s, lambda v, t: pol.action(v, sim.POLICY_INDEX))
        out.append(res.soups)
    return out


@lru_cache(maxsize=1)
def _reference_module():
    from skillforge.envs.overcooked import reference_policy

    return reference_policy


def reference_policy_code() -> str:
    return (Path(__file__).parent / "reference_policy.py").read_text()


def validate(grid: Grid, horizon: int, seed: int) -> tuple[bool, str, dict[str, Any]]:
    ok, why, feats = structural_check(grid)
    if not ok:
        return ok, why, feats
    if grid in set(package_grids().values()):
        return False, "identical to a package layout", feats
    try:
        soups = reference_soups(grid, horizon, [derive_seed("validate", seed, k) for k in range(3)])
    except Exception as e:  # planner failures on odd layouts
        return False, f"simulation error: {type(e).__name__}: {e}", feats
    feats["reference_soups"] = soups
    if sum(soups) < 1:
        return False, "reference policy + partner delivered no soup", feats
    return True, "ok", feats


def generate(family: str, seed: int, horizon: int, max_attempts: int = 60) -> tuple[Grid, dict[str, Any]]:
    """Deterministic: the same (family, seed) always yields the same valid layout."""
    fn = FAMILIES[family]
    last = ""
    for attempt in range(max_attempts):
        rng = random.Random(derive_seed("gen", family, seed, attempt))
        try:
            grid = fn(rng)
        except ValueError as e:
            last = str(e)
            continue
        ok, why, feats = validate(grid, horizon, seed)
        if ok:
            feats.update(family=family, gen_seed=seed, attempt=attempt)
            return grid, feats
        last = why
    raise RuntimeError(f"could not generate a valid {family} layout for seed {seed}: {last}")


def package_layout(name: str, horizon: int) -> tuple[Grid, dict[str, Any]]:
    """Standard package layout, with players swapped if only the swap is solvable
    (e.g. forced_coordination, where the partner would otherwise have to give)."""
    grid = package_grids()[name]
    for g, swapped in ((grid, False), (_swap_players(grid), True)):
        ok, _why, feats = structural_check(g)
        if ok:
            feats.update(family="package", package=name, players_swapped=swapped)
            return g, feats
    raise RuntimeError(f"package layout {name} is not solvable with this partner")
