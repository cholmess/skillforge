"""Trusted simulation core: builds the MDP, runs the fixed partner, plays one episode.

Used in two places with identical code paths:
  - inside the sandbox child (driver.py), where the policy chooses actions;
  - in the parent (env.py), which *replays* the recorded actions in a clean simulator to
    compute the official score and the trajectory. A policy that tampered with the child's
    simulator cannot change its score.

The partner is overcooked-ai's GreedyHumanModel with counter pickup enabled. It draws
randomness (only used to get unstuck) from a private RandomState, so the policy's own use
of numpy.random can never change the partner's behaviour.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

warnings.filterwarnings("ignore")
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    import numpy as np
    import overcooked_ai_py.planning.planners as _planners
    from overcooked_ai_py.agents.agent import GreedyHumanModel
    from overcooked_ai_py.mdp.actions import Action, Direction
    from overcooked_ai_py.mdp.overcooked_env import OvercookedEnv as _OCEnv
    from overcooked_ai_py.mdp.overcooked_mdp import OvercookedGridworld
    from overcooked_ai_py.planning.planners import NO_COUNTERS_PARAMS, MediumLevelActionManager

from skillforge.envs.overcooked import api

SOUP_VALUE = 20  # reward for one 3-onion soup
COOK_TIME = 20
POLICY_INDEX = 0
PARTNER_INDEX = 1

ACTION_TO_OC = {
    api.N: Direction.NORTH,
    api.S: Direction.SOUTH,
    api.E: Direction.EAST,
    api.W: Direction.WEST,
    api.STAY: Action.STAY,
    api.INTERACT: Action.INTERACT,
}
OC_TO_ACTION = {v: k for k, v in ACTION_TO_OC.items()}
DIR_TO_NAME = {Direction.NORTH: api.N, Direction.SOUTH: api.S, Direction.EAST: api.E, Direction.WEST: api.W}


class InvalidAction(Exception):
    def __init__(self, t: int, action: Any):
        super().__init__(f"invalid action {action!r} at step {t}; must be one of {api.ACTIONS}")
        self.t = t
        self.action = action


def grid_id(grid: tuple[str, ...] | list[str]) -> str:
    return hashlib.sha1("\n".join(grid).encode()).hexdigest()[:16]


def set_planner_cache_dir(path: str | Path) -> None:
    """overcooked-ai writes planner pickles to a module-level dir; point it somewhere writable.

    Layout names are content hashes of the grid, so a cached planner can never be stale.

    The path lives in two module globals: planners.py saves via its own copy, while
    data/planners loads via the original. Both must move, or every reload misses and the
    joint planner recomputes the motion planner ~400 times (0.3 s -> 18 s on coordination_ring).
    """
    import overcooked_ai_py.data.planners as _planner_data

    Path(path).mkdir(parents=True, exist_ok=True)
    _planners.PLANNERS_DIR = str(path)
    _planner_data.PLANNERS_DIR = str(path)


def build_mdp(grid: tuple[str, ...] | list[str]) -> OvercookedGridworld:
    with contextlib.redirect_stdout(io.StringIO()):
        return OvercookedGridworld.from_grid(
            list(grid),
            base_layout_params={
                "layout_name": "sf_" + grid_id(grid),
                "start_all_orders": [{"ingredients": ["onion", "onion", "onion"]}],
                "recipe_values": [SOUP_VALUE],
                "recipe_times": [COOK_TIME],
            },
        )


_MLAM_CACHE: dict[str, MediumLevelActionManager] = {}


def handoff_counters(grid: tuple[str, ...] | list[str]) -> list[tuple[int, int]]:
    """Counters adjacent to both players' regions. Empty when both share one region.

    The partner's planner only treats these as pickup spots. Using every counter makes the
    joint planner's precomputation explode (8 s on cramped_room, minutes on larger maps).
    """
    walk = {(x, y) for y, row in enumerate(grid) for x, c in enumerate(row) if c == " " or c.isdigit()}
    starts = {c: (x, y) for y, row in enumerate(grid) for x, c in enumerate(row) if c in "12"}

    def region(s):
        seen, stack = {s}, [s]
        while stack:
            x, y = stack.pop()
            for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                n = (x + dx, y + dy)
                if n in walk and n not in seen:
                    seen.add(n)
                    stack.append(n)
        return seen

    r0, r1 = region(starts["1"]), region(starts["2"])
    if r0 == r1:
        return []

    def touches(c, r):
        return any((c[0] + dx, c[1] + dy) in r for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)))

    return [(x, y) for y, row in enumerate(grid) for x, c in enumerate(row)
            if c == "X" and touches((x, y), r0) and touches((x, y), r1)]


def get_mlam(grid: tuple[str, ...] | list[str], mdp: OvercookedGridworld) -> MediumLevelActionManager:
    key = grid_id(grid)
    if key not in _MLAM_CACHE:
        counters = handoff_counters(grid)
        params = dict(NO_COUNTERS_PARAMS)
        params.update(counter_goals=counters, counter_drop=counters, counter_pickup=counters)
        with contextlib.redirect_stdout(io.StringIO()):
            _MLAM_CACHE[key] = MediumLevelActionManager(mdp, params)
    return _MLAM_CACHE[key]


class Partner:
    """GreedyHumanModel with a private RNG and one sanity guard.

    Guard: the partner never starts cooking an incomplete (1-2 onion) soup. Without it, the
    package's idle fallback ("go to the closest feature and interact") makes the partner cook
    whatever is in the pot whenever it has nothing reachable to fetch, which on split layouts
    happens every time it waits for a handoff. Verified in Phase 2 (forced_coordination: 0 soups
    without the guard).
    """

    def __init__(self, mlam: MediumLevelActionManager, seed: int, index: int = PARTNER_INDEX):
        self.mdp = mlam.mdp
        self.index = index
        self.agent = GreedyHumanModel(mlam)
        self.agent.set_agent_index(index)
        self._rng = np.random.RandomState(seed % 2**32)
        self.guard_triggers = 0

    def action(self, state) -> Any:
        saved = np.random.get_state()
        np.random.set_state(self._rng.get_state())
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                a, _ = self.agent.action(state)
        finally:
            self._rng.set_state(np.random.get_state())
            np.random.set_state(saved)
        if a == Action.INTERACT and self._would_cook_incomplete(state):
            self.guard_triggers += 1
            return Action.STAY
        return a

    def _would_cook_incomplete(self, state) -> bool:
        me = state.players[self.index]
        if me.held_object is not None:
            return False
        target = Action.move_in_direction(me.position, me.orientation)
        if self.mdp.get_terrain_type_at_pos(target) != "P":
            return False
        soup = state.objects.get(target)
        return (
            soup is not None
            and not soup.is_cooking
            and not soup.is_ready
            and len(soup.ingredients) < 3
        )


def make_layout(grid: tuple[str, ...] | list[str]) -> api.Layout:
    grid = tuple(grid)
    cells: dict[str, list[tuple[int, int]]] = {}
    walkable = set()
    for y, row in enumerate(grid):
        for x, c in enumerate(row):
            if c == " " or c.isdigit():
                walkable.add((x, y))
            else:
                cells.setdefault(c, []).append((x, y))
    clean = tuple("".join(" " if c.isdigit() else c for c in row) for row in grid)
    return api.Layout(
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


def make_state(oc_state, layout: api.Layout, horizon: int, delivered: int) -> api.State:
    players = tuple(
        api.Player(
            pos=tuple(p.position),
            facing=DIR_TO_NAME[tuple(p.orientation)],
            held=p.held_object.name if p.held_object is not None else None,
        )
        for p in oc_state.players
    )
    pots = []
    for pos in layout.pots:
        obj = oc_state.objects.get(pos)
        if obj is None:
            pots.append(api.Pot(pos, 0, False, False, None))
        else:
            started = obj.is_cooking or obj.is_ready
            pots.append(
                api.Pot(
                    pos=pos,
                    onions=len(obj.ingredients),
                    cooking=bool(obj.is_cooking),
                    ready=bool(obj.is_ready),
                    cook_time_remaining=int(obj.cook_time_remaining) if started else None,
                )
            )
    pot_set = set(layout.pots)
    counter_items = tuple(
        sorted((tuple(pos), obj.name) for pos, obj in oc_state.objects.items() if tuple(pos) not in pot_set)
    )
    return api.State(
        timestep=int(oc_state.timestep),
        horizon=horizon,
        players=players,
        pots=tuple(pots),
        counter_items=counter_items,
        delivered=delivered,
    )


@dataclass
class EpisodeResult:
    soups: int
    steps: int
    actions: list[str] = field(default_factory=list)
    trajectory: list[dict[str, Any]] | None = None


Chooser = Callable[[api.State, int], Any]  # (state, t) -> action string


def run_episode(
    grid: tuple[str, ...] | list[str],
    horizon: int,
    seed: int,
    choose: Chooser,
    record: bool = False,
) -> EpisodeResult:
    """Play one episode. `choose` picks the policy's action; raises InvalidAction on bad output."""
    mdp = build_mdp(grid)
    mlam = get_mlam(grid, mdp)
    layout = make_layout(grid)
    partner = Partner(mlam, seed)
    with contextlib.redirect_stdout(io.StringIO()):
        env = _OCEnv.from_mdp(mdp, horizon=horizon, info_level=0)
    env.reset()

    soups = 0
    actions: list[str] = []
    traj: list[dict[str, Any]] | None = [] if record else None
    for t in range(horizon):
        oc_state = env.state
        view = make_state(oc_state, layout, horizon, soups)
        a = choose(view, t)
        if not isinstance(a, str) or a not in ACTION_TO_OC:
            raise InvalidAction(t, a)
        pa = partner.action(oc_state)
        actions.append(a)
        if traj is not None:
            traj.append(_frame(view, a, OC_TO_ACTION.get(pa, api.STAY)))
        _, reward, done, _info = env.step((ACTION_TO_OC[a], pa))
        soups += int(reward) // SOUP_VALUE
        if done:
            break
    if traj is not None:
        final = make_state(env.state, layout, horizon, soups)
        traj.append(_frame(final, None, None))
    return EpisodeResult(soups=soups, steps=len(actions), actions=actions, trajectory=traj)


def _frame(view: api.State, a0: str | None, a1: str | None) -> dict[str, Any]:
    return {
        "t": view.timestep,
        "players": [{"pos": list(p.pos), "facing": p.facing, "held": p.held} for p in view.players],
        "pots": [
            {"pos": list(p.pos), "onions": p.onions, "cooking": p.cooking, "ready": p.ready,
             "remaining": p.cook_time_remaining}
            for p in view.pots
        ],
        "counters": [[pos[0], pos[1], item] for pos, item in view.counter_items],
        "actions": [a0, a1],
        "delivered": view.delivered,
    }


def replay(grid, horizon: int, seed: int, actions: list[str], record: bool = False) -> EpisodeResult:
    """Re-run recorded policy actions in a clean simulator."""

    def choose(_view, t):
        return actions[t] if t < len(actions) else api.STAY

    return run_episode(grid, horizon, seed, choose, record=record)


def default_planner_dir() -> Path:
    from skillforge import REPO_ROOT

    return Path(os.environ.get("SKILLFORGE_PLANNER_CACHE", REPO_ROOT / "runs" / "cache" / "planners"))
