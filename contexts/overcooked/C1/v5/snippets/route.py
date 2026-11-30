from collections import deque


def cell_dist(walk, src, blocked=()):
    dist, dq = {src: 0}, deque([src])
    while dq:
        c = dq.popleft()
        for dx, dy in ((0, -1), (0, 1), (1, 0), (-1, 0)):
            q = (c[0] + dx, c[1] + dy)
            if q in walk and q not in blocked and q not in dist:
                dist[q] = dist[c] + 1
                dq.append(q)
    return dist


def route_cells(walk, a, b):        # all cells on some shortest path a -> b
    da, db = cell_dist(walk, a), cell_dist(walk, b)
    return set(c for c in da if c in db and da[c] + db[c] == da.get(b, -1))


def refuge(walk, me, pa, avoid):    # nearest cell outside `avoid`, not reached through the partner
    free = sorted((d, c) for c, d in cell_dist(walk, me, (pa,)).items() if c not in avoid)
    return free[0][1] if free else None
