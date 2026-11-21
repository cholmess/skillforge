# Path planning on grids: textbook notes

## Representing a grid

A grid world is usually stored as a two-dimensional array or a list of strings. Each cell has coordinates (x, y). A cell's neighbors are the cells one step north, south, east and west, when four-connected movement is used. Cells that cannot be entered are obstacles. It is often convenient to precompute the set of walkable cells and, for each walkable cell, its list of walkable neighbors.

## Breadth-first search

Breadth-first search (BFS) finds shortest paths in unweighted graphs. It starts from the source, visits all cells at distance one, then all cells at distance two, and so on, using a first-in-first-out queue. Recording the predecessor of each visited cell lets you reconstruct the path by walking back from the goal. BFS runs in time proportional to the number of cells plus the number of edges.

A useful variant runs BFS from the goal instead of the source, producing a distance map: the distance from every cell to the goal. An agent can then move greedily to any neighbor whose distance is one less than its own. Distance maps can be cached when goals do not change.

Multi-source BFS starts with several cells in the queue at distance zero and computes the distance to the nearest of them. This is the standard way to find the nearest instance of any of several targets.

## Dijkstra and A*

When moves have different costs, Dijkstra's algorithm generalizes BFS using a priority queue keyed on the distance so far. A* adds a heuristic estimate of the remaining distance to the priority. With an admissible heuristic, one that never overestimates, A* still finds optimal paths while exploring fewer cells. On four-connected grids the Manhattan distance |dx| + |dy| is admissible.

## Goals that are not cells

Often the goal is not a cell to stand on but an object to stand next to. The usual approach is to compute the set of floor cells adjacent to the object and search for any of them, then turn to face the object. If the agent must face a particular direction to interact, the final step may be a turn rather than a move.

## Moving obstacles and other agents

Static planners assume the world does not change while the agent moves. When other agents move, a planned path can become blocked. Common approaches are replanning at every step, treating other agents' current cells as temporary obstacles, and reservation tables that record which cell each agent will occupy at each future time.

## Multi-agent path finding

Multi-agent path finding (MAPF) asks for collision-free paths for several agents at once. Optimal methods such as conflict-based search are expensive. Prioritized planning plans agents one at a time in a fixed order, each avoiding the reserved paths of earlier agents. It is fast but incomplete, and in narrow corridors the order matters a great deal.

## Complexity in practice

Grids in small games have at most a few hundred cells, so even running BFS several times per step is cheap. Clarity and correctness usually matter more than micro-optimization.
