from collections import deque
from skillforge.envs.overcooked.api import N, S, E, W

DV = {N: (0, -1), S: (0, 1), E: (1, 0), W: (-1, 0)}


def pose_bfs(walk, pos, facing, blocked=()):
    # dist[(cell, facing)] = number of actions; first[...] = action to take now (None at start)
    start = (pos, facing)
    dist, first = {start: 0}, {start: None}
    dq = deque([start])
    while dq:
        s = dq.popleft()
        for a, (dx, dy) in DV.items():
            q = (s[0][0] + dx, s[0][1] + dy)
            ns = (q, a) if (q in walk and q not in blocked) else (s[0], a)  # else: turn only
            if ns not in dist:
                dist[ns] = dist[s] + 1
                first[ns] = a if first[s] is None else first[s]
                dq.append(ns)
    return dist, first
