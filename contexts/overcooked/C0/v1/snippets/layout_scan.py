def scan(layout, DV):
    walk = set(tuple(c) for c in layout.walkable)
    tiles = {}                      # (x, y) -> 'X' | 'O' | 'D' | 'P' | 'S'
    for y, row in enumerate(layout.grid):
        for x, ch in enumerate(row):
            if (x, y) not in walk and ch in 'XODPS':
                tiles[(x, y)] = ch
    access = {}                     # tile -> [(floor cell, facing needed to interact)]
    for (x, y) in tiles:
        access[(x, y)] = [((x - dx, y - dy), a) for a, (dx, dy) in DV.items()
                          if (x - dx, y - dy) in walk]
    return walk, tiles, access
# my component = {cell for (cell, f) in pose_bfs(walk, my_pos, my_facing)[0]}
