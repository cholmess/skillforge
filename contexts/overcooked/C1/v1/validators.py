import skillforge.envs.overcooked.api as api
from skillforge.envs.overcooked.api import N, S, E, W, STAY, INTERACT

VALID = (N, S, E, W, STAY, INTERACT)
DV = {N: (0, -1), S: (0, 1), E: (1, 0), W: (-1, 0)}


def _mk(layout, pos, face, h0, h1, onions, mode):
    try:
        cells = sorted(tuple(c) for c in layout.walkable)
        other = [c for c in cells if c != pos][-1]
        rem = {'cook': 7, 'ready': 0}.get(mode)
        pots = []
        for y, row in enumerate(layout.grid):
            for x, ch in enumerate(row):
                if ch == 'P':
                    pots.append(api.Pot(pos=(x, y), onions=onions, cooking=(mode == 'cook'),
                                        ready=(mode == 'ready'), cook_time_remaining=rem))
        mk = api.Player
        pl = (mk(pos=pos, facing=face, held=h0), mk(pos=other, facing=N, held=h1))
        return api.State(players=pl, pots=tuple(pots), counter_items=(), timestep=5,
                         horizon=400, delivered=0)
    except Exception:
        return None


def _pot_pose(layout):
    walk = set(tuple(c) for c in layout.walkable)
    for y, row in enumerate(layout.grid):
        for x, ch in enumerate(row):
            for d, (dx, dy) in DV.items():
                if ch == 'P' and (x - dx, y - dy) in walk:
                    return (x - dx, y - dy), d
    return None, None


def check(Policy, layout):
    msgs = []
    try:
        st0 = sorted(tuple(c) for c in layout.walkable)[0]
        cases = [(st0, S, None, None, 0, 'idle'), (st0, S, 'onion', None, 2, 'idle'),
                 (st0, S, None, 'onion', 3, 'idle'), (st0, S, 'dish', None, 3, 'cook'),
                 (st0, S, 'dish', 'onion', 3, 'ready'), (st0, S, 'soup', None, 0, 'idle'),
                 (st0, S, 'onion', 'dish', 3, 'cook')]
        pose, d = _pot_pose(layout)
        if pose is not None:
            cases.append((pose, d, None, None, 2, 'idle'))
        for i, c in enumerate(cases):
            st = _mk(layout, *c)
            if st is None:
                return msgs
            tag = 'held=%s partner=%s pots=%d onions/%s' % (c[2], c[3], c[4], c[5])
            try:
                a = Policy(layout).action(st, 0)
            except Exception as e:
                msgs.append('policy raised %r when %s; guard None values and unreachable targets' % (e, tag))
                continue
            if a not in VALID:
                msgs.append('returned %r when %s; must be one of N/S/E/W/STAY/INTERACT' % (a, tag))
            elif i == 7 and a == INTERACT:
                msgs.append('INTERACT with empty hands facing a pot with 2 onions starts a worthless soup')
    except Exception:
        pass
    return msgs
