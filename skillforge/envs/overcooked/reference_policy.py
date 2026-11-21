"""Hand-written reference policy (baseline). Trusted author, but written as ordinary policy
code: it only uses allowed imports and runs through the same sandbox as model code.

Used by (a) the layout validator (a layout must be solvable by this policy + the partner) and
(b) the Phase 2 end-to-end test. It is never shown to any arm, teacher or mentor.

Strategy:
  - "cook" mode when a pot is reachable from my region: fill pots with 3 onions, start
    cooking, fetch a dish, plate and serve. Coordinates loosely with the partner via the
    shared state (does not chase a dish if the partner already holds one).
  - "feeder" mode when no pot is reachable (forced handoff layouts): carry onions and dishes
    to an empty counter that the partner can reach, without flooding it.
  - Movement: BFS treating the partner as an obstacle; when blocked for a few steps, retreat
    away from the partner for a few steps (the greedy partner cannot yield in corridors).
"""

from collections import deque

from skillforge.envs.overcooked.api import DIRECTIONS, E, INTERACT, N, S, STAY, W

MOVES = (N, S, E, W)


class Policy:
    def __init__(self, layout):
        self.L = layout
        self.walk = set(layout.walkable)
        self.prev_pos = None
        self.blocked_steps = 0
        self.retreat = 0

    # ---------- geometry ----------
    def region(self, start, blocked=None):
        seen = {start}
        q = deque([start])
        while q:
            c = q.popleft()
            for n in self.L.neighbors(c):
                if n not in seen and n != blocked:
                    seen.add(n)
                    q.append(n)
        return seen

    def adjacent_to(self, target, cells):
        x, y = target
        return [(x + dx, y + dy) for dx, dy in DIRECTIONS.values() if (x + dx, y + dy) in cells]

    def bfs_first_step(self, start, goals, blocked):
        """First move toward the nearest goal cell, or None."""
        if start in goals:
            return None, 0
        q = deque([(start, None, 0)])
        seen = {start}
        while q:
            c, first, d = q.popleft()
            for mv in MOVES:
                dx, dy = DIRECTIONS[mv]
                n = (c[0] + dx, c[1] + dy)
                if n in self.walk and n not in seen and n not in blocked:
                    f = first or mv
                    if n in goals:
                        return f, d + 1
                    seen.add(n)
                    q.append((n, f, d + 1))
        return None, None

    # ---------- acting on a target tile ----------
    def go_interact(self, me, other_pos, targets, region):
        """Walk next to the nearest target in `targets`, face it, INTERACT."""
        targets = [t for t in targets if self.adjacent_to(t, region)]
        if not targets:
            return STAY
        for t in targets:  # already adjacent?
            for mv in MOVES:
                dx, dy = DIRECTIONS[mv]
                if (me.pos[0] + dx, me.pos[1] + dy) == t:
                    return INTERACT if me.facing == mv else mv
        goals = set()
        for t in targets:
            goals.update(self.adjacent_to(t, self.walk))
        step, _ = self.bfs_first_step(me.pos, goals, {other_pos})
        if step is None:  # path blocked by the partner: head that way anyway (collision/yield logic below)
            step, _ = self.bfs_first_step(me.pos, goals, set())
        return step or STAY

    def wait_at(self, me, other_pos, target, region):
        """Stand next to `target` facing it, without interacting."""
        a = self.go_interact(me, other_pos, [target], region)
        return STAY if a == INTERACT else a

    # ---------- main ----------
    def action(self, state, agent_index):
        me = state.players[agent_index]
        other = state.players[1 - agent_index]

        # stuck detection -> retreat from the partner for a few steps
        if self.prev_pos == me.pos:
            self.blocked_steps += 1
        else:
            self.blocked_steps = 0
        self.prev_pos = me.pos
        if self.blocked_steps >= 3 and self.retreat == 0:
            self.retreat = 3 + (state.timestep % 3)
        if self.retreat > 0:
            self.retreat -= 1
            mv = self.retreat_move(me, other)
            if mv is not None:
                return mv

        region = self.region(me.pos)
        partner_region = self.region(other.pos)
        my_pots = [p for p in state.pots if self.adjacent_to(p.pos, region)]
        if my_pots:
            return self.cook(state, me, other, region, my_pots)
        return self.feed(state, me, other, region, partner_region)

    def retreat_move(self, me, other):
        best, best_d = None, -1
        for mv in MOVES:
            dx, dy = DIRECTIONS[mv]
            n = (me.pos[0] + dx, me.pos[1] + dy)
            if n in self.walk and n != other.pos:
                d = abs(n[0] - other.pos[0]) + abs(n[1] - other.pos[1]) + 0.1 * len(self.L.neighbors(n))
                if d > best_d:
                    best, best_d = mv, d
        return best

    def cook(self, state, me, other, region, pots):
        items = state.items_on_counters()
        held = me.held
        if held == "soup":
            return self.go_interact(me, other.pos, self.L.serving, region)
        if held == "dish":
            ready = [p.pos for p in pots if p.ready]
            if ready:
                return self.go_interact(me, other.pos, ready, region)
            cooking = sorted((p for p in pots if p.cooking), key=lambda p: p.cook_time_remaining)
            target = cooking[0] if cooking else max(pots, key=lambda p: p.onions)
            return self.wait_at(me, other.pos, target.pos, region)
        if held == "onion":
            open_pots = [p.pos for p in pots if not p.cooking and not p.ready and p.onions < 3]
            if open_pots:
                return self.go_interact(me, other.pos, open_pots, region)
            free = [c for c in self.L.counters if c not in items]
            return self.go_interact(me, other.pos, free, region)
        # empty hands
        full = [p.pos for p in pots if p.onions == 3 and not p.cooking and not p.ready]
        if full:
            return self.go_interact(me, other.pos, full, region)
        soon = any(p.cooking or p.ready for p in pots)
        partner_has_dish = other.held in ("dish", "soup")
        need_onions = any(not p.cooking and not p.ready and p.onions < 3 for p in pots)
        if (soon and not partner_has_dish) or not need_onions:
            src = list(self.L.dish_dispensers) + [c for c, it in items.items() if it == "dish"]
            return self.go_interact(me, other.pos, src, region)
        src = list(self.L.onion_dispensers) + [c for c, it in items.items() if it == "onion"]
        return self.go_interact(me, other.pos, src, region)

    def feed(self, state, me, other, region, partner_region):
        items = state.items_on_counters()
        shared = [c for c in self.L.counters if self.adjacent_to(c, region) and self.adjacent_to(c, partner_region)]
        if not shared:
            return STAY
        if me.held is not None:
            free = [c for c in shared if c not in items]
            return self.go_interact(me, other.pos, free, region) if free else STAY

        onions_staged = sum(1 for c in shared if items.get(c) == "onion") + (other.held == "onion")
        dishes_staged = sum(1 for c in shared if items.get(c) == "dish") + (other.held in ("dish", "soup"))
        need = sum(3 - p.onions for p in state.pots if not p.cooking and not p.ready)
        soon = any(p.cooking or p.ready for p in state.pots)
        free_slots = sum(1 for c in shared if c not in items)
        if free_slots == 0:
            return STAY
        if soon and dishes_staged == 0:
            return self.go_interact(me, other.pos, self.L.dish_dispensers, region)
        if onions_staged < min(need, 3):
            return self.go_interact(me, other.pos, self.L.onion_dispensers, region)
        if dishes_staged == 0:
            return self.go_interact(me, other.pos, self.L.dish_dispensers, region)
        return STAY
