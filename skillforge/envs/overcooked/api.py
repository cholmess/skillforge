"""Policy-facing types for the Overcooked environment.

This module is the *only* part of the env that policy code may import
(`from skillforge.envs.overcooked.api import ...`). It has no dependency on overcooked-ai,
and every object a policy receives is an immutable snapshot, so a policy cannot touch the
simulator.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

Pos = tuple[int, int]  # (x, y); x grows to the right, y grows DOWNWARD (row index)

N, S, E, W, STAY, INTERACT = "N", "S", "E", "W", "STAY", "INTERACT"
ACTIONS = (N, S, E, W, STAY, INTERACT)
DIRECTIONS: dict[str, Pos] = {N: (0, -1), S: (0, 1), E: (1, 0), W: (-1, 0)}


@dataclass(frozen=True)
class Layout:
    """Static map. Given once to Policy.__init__."""

    width: int
    height: int
    grid: tuple[str, ...]  # rows; ' ' floor, X counter, O onions, D dishes, P pot, S serving
    walkable: frozenset[Pos]  # floor cells agents can stand on
    counters: tuple[Pos, ...]  # X cells (items can be placed on / picked from these)
    onion_dispensers: tuple[Pos, ...]
    dish_dispensers: tuple[Pos, ...]
    pots: tuple[Pos, ...]
    serving: tuple[Pos, ...]

    def tile(self, pos: Pos) -> str:
        x, y = pos
        if 0 <= y < self.height and 0 <= x < self.width:
            return self.grid[y][x]
        return "X"

    def neighbors(self, pos: Pos) -> list[Pos]:
        """Walkable 4-neighbours of a cell."""
        x, y = pos
        return [(x + dx, y + dy) for dx, dy in DIRECTIONS.values() if (x + dx, y + dy) in self.walkable]


def layout_from_grid(grid: tuple[str, ...] | list[str]) -> Layout:
    """Build a Layout from map rows (digits 1/2 mark the players' start cells and are floor)."""
    grid = tuple(grid)
    cells: dict[str, list[Pos]] = {}
    walkable = set()
    for y, row in enumerate(grid):
        for x, c in enumerate(row):
            if c == " " or c.isdigit():
                walkable.add((x, y))
            else:
                cells.setdefault(c, []).append((x, y))
    clean = tuple("".join(" " if c.isdigit() else c for c in row) for row in grid)
    return Layout(
        width=max(len(r) for r in grid),
        height=len(grid),
        grid=clean,
        walkable=frozenset(walkable),
        counters=tuple(cells.get("X", [])),
        onion_dispensers=tuple(cells.get("O", [])),
        dish_dispensers=tuple(cells.get("D", [])),
        pots=tuple(cells.get("P", [])),
        serving=tuple(cells.get("S", [])),
    )


@dataclass(frozen=True)
class Player:
    pos: Pos
    facing: str  # one of N, S, E, W
    held: Optional[str]  # None, "onion", "dish" or "soup"


@dataclass(frozen=True)
class Pot:
    pos: Pos
    onions: int  # 0..3 onions currently in the pot
    cooking: bool  # cooking has started and is not finished
    ready: bool  # finished; pick up with a dish
    cook_time_remaining: Optional[int]  # None until cooking starts; 0 when ready


@dataclass(frozen=True)
class State:
    """Snapshot given to Policy.action every step."""

    timestep: int
    horizon: int
    players: tuple[Player, ...]  # players[agent_index] is you; the other one is the partner
    pots: tuple[Pot, ...]
    counter_items: tuple[tuple[Pos, str], ...]  # items lying on counters: ((pos, "onion"|"dish"|"soup"), ...)
    delivered: int  # soups delivered so far in this episode (by either player)

    def items_on_counters(self) -> dict[Pos, str]:
        return dict(self.counter_items)


API_DOCS = '''
# Overcooked policy API

Write a module that defines:

```python
from skillforge.envs.overcooked.api import Layout, State, N, S, E, W, STAY, INTERACT

class Policy:
    def __init__(self, layout: Layout):
        ...                                  # called once per episode

    def action(self, state: State, agent_index: int) -> str:
        ...                                  # called every step; return one of N, S, E, W, STAY, INTERACT
```

You control player `agent_index` (always 0, shown as `1` on the map). The partner is player 1
(shown as `2`).

## Coordinates and tiles
- Positions are `(x, y)`; `x` grows to the right and **`y` grows downward** (y is the row index).
  `N` = (0, -1), `S` = (0, +1), `E` = (+1, 0), `W` = (-1, 0).
- `layout.grid[y][x]`: `' '` floor, `X` counter, `O` onion dispenser, `D` dish dispenser,
  `P` pot, `S` serving window. Only floor cells (`layout.walkable`) can be stood on.
- `layout.neighbors(pos)` returns the walkable 4-neighbours of a cell.

## Dynamics
- **Moving:** a move action always turns you to face that direction. You also step into the
  cell if it is walkable and free. Moving toward a counter, pot, dispenser or window only turns you.
- **Collisions:** if both players try to enter the same cell, or swap cells, neither moves.
- **INTERACT** acts on the tile you are *facing* (the cell next to you in your facing direction):
  - onion dispenser `O` / dish dispenser `D` with empty hands: pick up an onion / a dish.
  - counter `X`: put down what you hold if the counter is empty; pick up the item on it if your hands are empty.
  - pot `P` holding an onion: add it (max 3 onions; not while cooking or ready).
  - pot `P` with empty hands: **starts cooking whatever is in the pot (1 to 3 onions).** Only a
    3-onion soup matches the order; a 1- or 2-onion soup is worth nothing.
  - pot `P` holding a dish when the soup is ready: pick up the soup (the dish becomes `"soup"`).
  - serving window `S` holding a soup: deliver it. A 3-onion soup scores 1 point.
- Cooking takes 20 steps after it starts. `Pot.cook_time_remaining` counts down.

## State
- `state.players[i]`: `pos`, `facing` (N/S/E/W) and `held` (None, "onion", "dish" or "soup").
- `state.pots`: one `Pot` per pot tile, with `onions`, `cooking`, `ready` and `cook_time_remaining`.
- `state.counter_items`: items lying on counters, as `(pos, item)` pairs; `state.items_on_counters()` returns a dict.
- `state.timestep`, `state.horizon`, `state.delivered`.

## Rules for policy code
- Allowed imports: `math, collections, heapq, itertools, functools, typing, dataclasses, enum,
  bisect, numpy` and `skillforge.envs.overcooked.api`. No file, network or OS access.
- `eval`/`exec`/`open`/`getattr`/`setattr` and dunder attributes (`__x__`) are not allowed.
- Returning anything other than one of the six action strings makes the whole run invalid (score 0),
  as does raising an exception or exceeding the time limit (60 s for all episodes together).
'''
