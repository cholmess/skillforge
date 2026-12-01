import skillforge.envs.overcooked.api as api
from skillforge.envs.overcooked.api import N, S, E, W, STAY, INTERACT

DV = {N: (0, -1), S: (0, 1), E: (1, 0), W: (-1, 0)}


def _mk(layout, pos, face, h0, h1, onions, mode, other=None, t=5):
    try:
        other = other or [c for c in sorted(tuple(c) for c in layout.walkable) if c != pos][-1]
        grid = [((x, y), ch) for y, row in enumerate(layout.grid) for x, ch in enumerate(row)]
        pots = tuple(api.Pot(pos=p, onions=onions, cooking=(mode == 'cook'), ready=(mode == 'ready'), cook_time_remaining={'cook': 7, 'ready': 0}.get(mode)) for p, ch in grid if ch == 'P')
        pl = (api.Player(pos=pos, facing=face, held=h0), api.Player(pos=other, facing=N, held=h1))
        return api.State(players=pl, pots=pots, counter_items=(), timestep=t, horizon=400, delivered=0)
    except Exception:
        return None


def _dist(walk, src, blocked=()):
    dist, order = {src: 0}, [src]
    for c in order:
        for dx, dy in DV.values():
            q = (c[0] + dx, c[1] + dy)
            if q in walk and q not in blocked and q not in dist:
                dist[q] = dist[c] + 1
                order.append(q)
    return dist


def _step(me, a):
    return (me[0] + DV[a][0], me[1] + DV[a][1]) if a in DV else None


def check(Policy, layout):
    msgs = []
    try:
        walk = set(tuple(c) for c in layout.walkable)
        st0, acc = sorted(walk)[0], {}
        for y, row in enumerate(layout.grid):
            for x, ch in enumerate(row):
                for d, (dx, dy) in DV.items():
                    if ch in ('P', 'O', 'D') and (x - dx, y - dy) in walk:
                        acc.setdefault(ch, []).append(((x - dx, y - dy), d, (x, y)))
        cases = [(st0, S, None, None, 0, 'idle'), (st0, S, 'onion', None, 2, 'idle'), (st0, S, None, 'onion', 3, 'idle'),
                 (st0, S, 'dish', None, 3, 'cook'), (st0, S, 'dish', 'onion', 3, 'ready'),
                 (st0, S, 'soup', None, 0, 'idle'), (st0, S, 'onion', 'dish', 3, 'cook')]
        pp = acc.get('P', [])
        cases += [pp[0][:2] + (None, None, 2, 'idle')] if pp else []
        for i, c in enumerate(cases):
            st = _mk(layout, *c)
            if st is None:
                return msgs
            try:
                a = Policy(layout).action(st, 0)
            except Exception as e:
                a = 'exception %r' % (e,)
            if a not in DV and a not in (STAY, INTERACT):
                msgs.append('got %s for (held, partner held, pot onions, pot mode)=%r; return one of the six actions; pot.onions is an int, positions are tuples, guard None and unreachable targets' % (a, c[2:]))
            elif i == 7 and a == INTERACT:
                msgs.append('INTERACT with empty hands facing a pot with 2 onions starts a worthless soup')
        one = [p for p in pp if sum(1 for q in pp if q[2] == p[2]) == 1]
        near = [c for c, v in (_dist(walk, one[0][0]) if one else {}).items() if v >= 2]
        if near and len(_dist(walk, st0)) == len(walk):
            pol = Policy(layout)
            st = _mk(layout, one[0][0], one[0][1], None, 'dish', 3, 'ready', near[0])
            if st is not None and all(pol.action(st, 0) in (STAY, INTERACT) for _ in range(8)):
                msgs.append('you stay empty-handed on the only access cell of a ready pot while the partner holds the dish 2 cells away: idle through park(), never a bare STAY on a hot cell')
        if all(k in acc for k in ('P', 'O', 'D')):
            pc, oc, dc = acc['P'][0][0], acc['O'][0][0], acc['D'][0][0]
            cuts = [c for c in sorted(walk - {pc, oc}) if oc in _dist(walk, pc)
                    and not {oc, dc} & set(_dist(walk, pc, (c,)))]
            me = cuts[len(cuts) // 2] if cuts else st0
            side = _dist(walk, pc, (me,)) if cuts else {}
            front = [(d, _step(me, d)) for d in DV if _step(me, d) in side]
            pol, ok = Policy(layout), not front
            for t in range(12):
                st = None if ok else _mk(layout, me, front[0][0], 'onion', None, 1, 'idle', front[0][1], 5 + t)
                ok = ok or st is None or _step(me, pol.action(st, 0)) in walk - {front[0][1]}
            if not ok:
                msgs.append('head-on in the one-wide passage (you hold an onion, the partner faces you from the pot side, empty-handed): in 12 calls you never stepped back. It never yields, so STAY or pushing into it is a permanent deadlock. When no path exists with its cell blocked, walk back to a pocket off its lanes (snippets/backoff.py)')
    except Exception:
        pass
    return msgs
