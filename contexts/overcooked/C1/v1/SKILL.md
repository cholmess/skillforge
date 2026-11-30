# Overcooked with a scripted greedy partner: skill v1

## Mental model

A soup is a fixed chain of interactions: 3x (onion source -> pot), 1x start (empty-handed INTERACT on a pot holding exactly 3), a 20-step cook, 1x (dish source -> pot), 1x (pot -> serving window). The score is the number of chains completed in 400 steps by the team, so what you optimise is **throughput** (walking steps per soup) and **never stalling**.

The partner already runs this whole chain alone, greedily. You add value in three ways:

1. Do work in parallel: a second carrier, a second pot, or the dish trip while it carries onions.
2. Do the legs it physically cannot do when a wall separates you. You are the only one who ever uses counters as a relay.
3. Do not get in its way. It never yields, so every standoff is yours to resolve.

A stalled team scores 0 while the run still shows `valid=True`. My worst result (0 soups on a tiny ring map) came from clever waiting logic that left both of us waiting on each other, and I submitted it without a dev run. A plain greedy state machine that treats the partner as an obstacle scored 9 on a harder map. **Build the simple robust version first, measure it, then add one refinement at a time.**

Rough scores from my runs, to calibrate yours:

| Map type | Soups per episode |
|---|---|
| Long single-file corridor | 5-8 |
| Small shared room or ring | 9-12 |
| Both sides self-sufficient (parallel pots) | about 20 |
| Counter-relay map (I supply, partner cooks) | 6-11 |

A score of 0-3 means a deadlock or oscillation, not a tuning problem.

## Key concepts

**1. Read everything from the Layout, once.**
- Build `walk` (the set of `layout.walkable`) and a tile dictionary for X/O/D/P/S.
- For every tile, build its *access poses*: (floor cell next to it, facing direction toward it). See `snippets/layout_scan.py`.
- An interaction needs a pose, not a cell: you must stand on the cell AND face the tile.

**2. Navigate in pose space.**
- Run a BFS over (cell, facing) states where each of N/S/E/W either steps or, if the target cell is not free floor, only turns. See `snippets/bfs_pose.py`.
- This gives exact action counts including turns, and a first action.
- If your goal pose has distance 0, return INTERACT. Otherwise return `first[pose]`.
- Run it twice per step: once with the partner's cell blocked (preferred) and once unblocked (fallback, and a "true distance" for comparisons).

**3. Topology decides your role.** On the first call, flood-fill from your position and from the partner's position (take them from `state.players`, not from the grid).
- *Same component*: shared kitchen. You are a second greedy cook who yields.
- *Different components*: for each of O, D, P, S, compute who can reach it. Then:
  - If you can reach O, D, P and S, run the full chain yourself (pots in the dividing wall may be shared; coordinate through pot state).
  - If you can reach no pot, you are the **supplier**. Move onions and dishes from your dispensers to *shared counters* (X tiles with an access cell in both components).
  - In mixed cases, any leg whose two ends are not both reachable by one player must be relayed over a shared counter by you. The partner never puts anything down.
- Always filter targets by "has an access cell in MY component". An unreachable target gives no path, which gives STAY forever.

**4. Pot state machine.** Normalise each pot to one of `fill` (<3 onions, idle), `full` (3 onions, not started), `cooking`, `ready`. See `snippets/pot_view.py`.
- `cook_time_remaining` is `None` when not cooking.
- A ready pot has `cooking=False`.
- Empty-handed INTERACT on a `fill` pot holding 1-2 onions starts a worthless soup and wastes the pot for 20+ steps. Only INTERACT empty-handed on a pot when `onions == 3`.

**5. Partner model (GreedyHumanModel).** Its next goal follows from what it holds:
- onion -> nearest non-full idle pot
- dish -> a cooking or ready pot (it waits there)
- soup -> serving window
- empty hands -> dish source if any soup is cooking or ready; else start a full pot; else onion source

Use this for two things only:
- (a) Bookkeeping. Count its held onion toward the pot it is heading to. Count its held dish as covering one soup.
- (b) Not standing on its route or its target pose.

When it holds an item with no valid target (an onion while every pot is full or cooking; no dish available while a soup is ready), it stands still or paces two cells. Pacing means it is missing something. Usually only you can provide it: bring a dish, or empty a pot.

**6. Handoffs over counters (separated maps).**
- Rank shared counters by (partner's walk from the counter to its pot) + (your walk from the dispenser).
- The partner picks up onions when a pot needs filling, and a dish when a soup is cooking or ready.
- Shared counters are a tiny buffer. Budget them:
  - onions in the pipeline (in pots + on shared counters + in partner's hand) should not exceed what the fillable pots need;
  - **always keep one shared counter free for a dish.** I filled all three with onions once; the soup went ready, there was no dish slot, and the partner paced forever.
- Counters only you can reach are free staging space, e.g. to pre-fetch the next dish.

**7. Dish timing.**
- Exactly one dish per cooking, ready or full pot. Count dishes already in play: yours, the partner's, and those on reachable counters.
- Fetch the dish when `remaining <= trip length (to dish source, then to pot) + small margin`, or when there is nothing else useful to do.
- Fetching too early ties up your hands. Fetching too late leaves the soup idle.
- With a dish in hand and the soup still cooking: go to the pot pose and wait there (STAY, or INTERACT only once it is ready).

**8. Deadlocks and corridors.**
- Collisions cancel both moves and the partner will try the same move forever.
- Keep a stuck counter (`snippets/stuck.py`). When nothing has changed for about 3 steps and you share a component, you must move off its line.
- Step to a free neighbour that is not on the partner's shortest path to its goal. Prefer a side pocket, and commit to it for a few steps so you do not bounce straight back.
- One-wide corridors cannot be passed. Before entering one, check whether the partner is inside or about to enter from the other end. If so, wait in a cell outside its route. Waiting 3 steps is cheaper than a standoff.

## Decision principles

Decide by what you hold. Among candidate tiles, pick by pose-BFS cost with deterministic tie-breaks.

- **Holding soup:** go to the nearest reachable serving window. Nothing else matters. If none is reachable, put it on a shared counter.
- **Holding dish:**
  - Go to the pot minimising `max(my_distance, remaining)`. Skip a pot the partner's dish is clearly closer to, if another soup exists.
  - If there is no soup and none is imminent (no full pot, no pot at 2 with an onion on its way): wait a few steps, then drop the dish on a spare counter rather than hold it forever.
- **Holding onion:**
  - Go to a reachable `fill` pot. Prefer the fuller pot: finish one pot rather than spread onions.
  - Do not target a pot that the partner's held onion will fill first (onions + its incoming onion >= 3) if another pot exists.
  - If there is no fillable pot: the supplier puts it on a shared counter (respecting the budget). Otherwise drop it on a spare counter if a dish is needed, or else wait near the pot but off the access cell.
- **Empty hands**, in order:
  1. A reachable `full` pot: start it, unless the partner is empty-handed and strictly closer.
  2. Soups (cooking, ready, full) outnumber dishes in play and the timing rule says go: get a dish from the dispenser or a counter.
  3. A fillable pot still needs onions beyond what is already on the way: get an onion.
  4. Otherwise pre-fetch a dish if a soup is coming, or step off access cells and off the partner's path and STAY.
- **Supplier with empty hands:**
  1. If a partner pot is full, cooking or ready and no dish is in its pipeline (its hand or shared counters), and it has no dish dispenser of its own: bring a dish.
  2. Otherwise bring onions up to the budget.
  3. Otherwise STAY.
- **Shared pots across a wall:** treat the partner as slow but reliable. If a soup has been ready for about 8 or more steps and you can reach a dish and a window, take it yourself.
- **Two pots:** keep filling the second while the first cooks. This is where most extra throughput comes from.
- **Never wait on the partner without a timeout.** Any "let the partner do it" branch must expire after a few steps, after which you do it yourself.
- **Path choice:** use the partner-blocked path if it exists and is not much longer than the free path (a few steps at most). Otherwise follow the free path and wait behind the partner. The stuck counter handles a true standoff.
- Always return something legal. Wrap the decision in try/except and fall back to STAY. Validate the action string before returning.

## Common mistakes

- **Banned names cause a static_check failure and a score of 0.**
  - A variable called `dir`, any `__dunder__` (including `type(e).__name__`), `getattr`, `eval`, `open` are all rejected.
  - Use `d`, `face`, `repr(e)`.
  - Detect: run_dev reports `static_check`. I hit this twice.
- **`None` arithmetic on `cook_time_remaining`, or assuming `cooking` is True when ready.**
  - Detect: a crash, or a dish that never goes to a ready pot.
  - Fix: use the normalised pot view everywhere.
- **Starting a 1-2 onion pot.**
  - Cause: arriving empty-handed at a pot pose and pressing INTERACT (e.g. after a path plan made for another purpose).
  - Fix: guard every empty-hand pot INTERACT with `onions == 3`.
- **Two-cell oscillation** (N, S, N, S ... with unchanged hands).
  - Cause: the target flips between equal-cost options, or the blocked and unblocked plans disagree on alternate steps.
  - Detect: position alternates and the score is near 0.
  - Fix: deterministic tie-breaks (sort tiles), and hysteresis (keep the previous target unless the new one is better by 2 or more).
- **Mutual waiting or head-on standoff.**
  - Detect: the full state signature (both players plus pots) is unchanged for 3 or more steps.
  - Fix: the sidestep rule from concept 8, and timeouts on all waiting branches.
  - The sidestep must not undo itself on the next step. Commit for 2-4 steps or to a chosen refuge cell.
- **Clogging shared counters** with one item type (see concept 6).
  - Detect: the partner paces, the pot is ready, and all shared counters hold onions.
  - Fix: reserve a slot and cap the onion stock.
- **Holding a useless item forever** (a dish with no soup, an onion with all pots full).
  - Fix: timeout, then drop on a counter that is not a needed handoff slot and not in a corridor mouth.
- **Double dish.** Both of you fetch a dish for one soup. Count the partner's held dish and its likely dish trip before taking yours. If you end up with a spare, keep it for the next soup only if a pot is about to be full.
- **Fourth onion.** Arriving with an onion at a pot the partner just filled. Re-evaluate the target every step and include the partner's held onion in the count.
- **Idling on a hot cell** (a pot, dispenser or window access cell, or a corridor). The partner just bumps into you. Idle elsewhere.
- **Swallowing your own bugs.** A blanket try/except that returns STAY turns a crash into a silent score of 0. While developing, keep a `DEBUG` flag that re-raises.
- **Submitting untested code or over-engineering.** My 0 score was a complicated, never-measured policy. Every submit must be a version that run_dev has scored.

## Self-check

1. run_dev reports `valid=True` with no static_check or crash. The package validator also runs here: fix every message it prints.
2. The score is in the expected band for the topology (see Mental model), and the three episodes agree within about 1 soup. A big spread or a zero means an intermittent deadlock.
3. If the score is 0-3, get a trace.
   - Temporarily accumulate a compact log string per step: timestep, both positions, both held items, pot states, your action.
   - `raise RuntimeError(log)` at a chosen timestep, e.g. 120.
   - The crash message shows the tail of the log. Look for repeating patterns.
   - Remove the raise (`DEBUG=False`) before the next scored run.
4. Mentally run your code on the other topologies: same room, separated with no pot on your side, separated and self-sufficient, one-wide corridor, two pots, several dispensers. Check that:
   - no coordinates are hard-coded;
   - every target list is filtered by reachability;
   - every branch has a fallback action.
5. Keep per-step work small: a couple of BFS runs per step is fine. The total budget is 60 s for 1200 calls.
6. Change one thing per run_dev and keep the best-scoring version. Submit that one, not the newest.
