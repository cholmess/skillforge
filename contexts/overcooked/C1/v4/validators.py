import skillforge.envs.overcooked.api as api
from skillforge.envs.overcooked.api import N, S, E, W, STAY, INTERACT

DV = {N: (0, -1), S: (0, 1), E: (1, 0), W: (-1, 0)}


def _mk(layout, pos, face, h0, h1, onions, mode, other=None):
    try:
        other = other or [c for c in sorted(tuple(c) for c in layout.walkable) if c != pos][-1]
        pots = tuple(api.Pot(pos=(x, y), onions=onions, cooking=(mode == 'cook'), ready=(mode == 'ready'),
                             cook_time_remaining={'cook': 7, 'ready': 0}.get(mode))
                     for y, row in enumerate(layout.grid) for x, ch in enumerate(row) if ch == 'P')
        pl = (api.Player(pos=pos, facing=face, held=h0), api.Player(pos=other, facing=N, held=h1))
        return api.State(players=pl, pots=pots, counter_items=(), timestep=5, horizon=400, delivered=0)
    except Exception:
        return None


def _dist(walk, src):
    dist, order = {src: 0}, [src]
    for c in order:
        for dx, dy in DV.values():
            q = (c[0] + dx, c[1] + dy)
            if q in walk and q not in dist:
                dist[q] = dist[c] + 1
                order.append(q)
    return dist


def check(Policy, layout):
    msgs = []
    try:
        walk = set(tuple(c) for c in layout.walkable)
        st0 = sorted(walk)[0]
        connected = len(_dist(walk, st0)) == len(walk)
        cases = [(st0, S, None, None, 0, 'idle'), (st0, S, 'onion', None, 2, 'idle'),
                 (st0, S, None, 'onion', 3, 'idle'), (st0, S, 'dish', None, 3, 'cook'),
                 (st0, S, 'dish', 'onion', 3, 'ready'), (st0, S, 'soup', None, 0, 'idle'),
                 (st0, S, 'onion', 'dish', 3, 'cook')]
        poses = []
        for y, row in enumerate(layout.grid):
            for x, ch in enumerate(row):
                acc = [((x - dx, y - dy), d) for d, (dx, dy) in DV.items() if (x - dx, y - dy) in walk]
                if ch == 'P' and acc:
                    poses.append((acc[0], len(acc)))
        if poses:
            cases.append(poses[0][0] + (None, None, 2, 'idle'))
        for i, c in enumerate(cases):
            st = _mk(layout, *c)
            if st is None:
                return msgs
            try:
                a = Policy(layout).action(st, 0)
            except Exception as e:
                a = 'exception %r' % (e,)
            if a not in DV and a not in (STAY, INTERACT):
                msgs.append('got %s for (held, partner held, pot onions, pot mode)=%r; return one of the six actions, guard None values and unreachable targets' % (a, c[2:]))
            elif i == 7 and a == INTERACT:
                msgs.append('INTERACT with empty hands facing a pot with 2 onions starts a worthless soup')
        for (cell, d), k in poses:
            dd = _dist(walk, cell)
            near = [c for c in dd if dd[c] >= 2]
            if k == 1 and near and connected:
                pol = Policy(layout)
                st = _mk(layout, cell, d, None, 'dish', 3, 'ready', near[0])
                if st is not None and all(pol.action(st, 0) in (STAY, INTERACT) for _ in range(8)):
                    msgs.append('you stay empty-handed on the only access cell of a ready pot while the partner holds the dish 2 cells away: idle through park(), never a bare STAY on a hot cell')
                break
    except Exception:
        pass
    return msgs
