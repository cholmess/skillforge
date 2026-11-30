# Overcooked with a scripted greedy partner: skill v5

## Mental model

A soup is a fixed chain: 3x (onion -> pot), 1x start (empty-handed INTERACT on a pot holding exactly 3), a 20-step cook, 1x (dish -> pot), 1x (pot -> window). The score is the number of chains finished in 400 steps: optimise **throughput** and **never stall**.

The partner runs the whole chain alone, greedily and serially. You add value by (1) carrying in parallel, (2) relaying over counters when a wall separates you, and (3) staying out of its way. It never yields, so **every standoff is yours to resolve, by moving away**.

**Floor** = what the partner makes alone, about `400 / (4 * round_trip + 25)`. A deadlock scores below the floor.

| Map type | Floor | Run-1 design | Target |
|---|---|---|---|
| Passage, pot + dish + window on your side | 4-5 | 5 | 5-6 (stop there) |
| Passage, sources one side, pot the other | 3-4 | 6-7 | 7-8 |
| Small shared room or ring | 6 | 11-12 | 11-13 |
| Counter relay, partner cooks | 0 | 6 | 7-9 |

A score of 0-3, or uneven episodes, means a deadlock.

**Workflow.**
- Run 1 is the safe design for the topology (concept 3), run with `DEBUG=True` and the stall detector (Self-check 3). A deadlock then shows its trace in run 1 itself.
- Save the source and score of every run. Later runs add one ladder rung each.
- **Submit the saved source with the highest measured score**, with `DEBUG=False`.
- Never submit a version that has not scored above 0 if something safer is available (Tip 4).

## Key concepts

**1. Read everything from the Layout, once. Types:**
- Positions are `(x, y)` tuples.
- **`pot.onions` is an int** (never `len()` it).
- `cook_time_remaining` is None when not cooking.
- Access poses of a tile `(x, y)`: `((x-dx, y-dy), a)` for each direction `a` whose cell is walkable. An interaction needs the cell AND the facing.
- `hot` = all access cells of P, O, D and S tiles.
- `cut` = cells whose removal disconnects the floor (one-wide passages).

**2. Navigate in pose space** (`snippets/bfs_pose.py`). Goal pose at distance 0 -> INTERACT, else `first[pose]`.

**3. Topology decides the role.** Flood-fill from both players on the first call.

- **Different components:** work out who reaches O, D, P, S.
  - You reach all four: run the chain yourself.
  - You reach no pot: you are the **supplier**.
  - **Shared counter** = an X tile with an access cell in your component and one in the partner's. Everything for the partner goes on these and nowhere else.
- **Same component, no cut cell between pot and onions (room or ring):** full second cook.
- **Same component, with a passage.** Block the cut cells and flood from the pot's access cell. Is the dish access cell still reachable?
  - **Yes (pot-side case):** you never enter the passage, and the partner hauls every onion.
    - Empty hands: start a `full` pot; otherwise fetch a dish at once if nobody holds one.
    - Dish: wait on a non-hot, non-cut cell beside the pot. Step in when the soup is cooking or ready.
    - Soup: serve.
  - **No (everything-crosses case):** full second cook.
    - The "dish at once" rule above does **not** apply here. A dish before the pot is nearly full only blocks the corridor.
    - Use the last-trip rule (concept 7) and the movement rules (concept 8).

**4. Pot states.**
- `ready`: `pot.ready` (`cooking` is False then).
- `cooking`: `pot.cooking`.
- `full`: 3 onions, idle. Needs an empty-handed INTERACT.
- `fill`: fewer than 3, idle. Never INTERACT on it empty-handed.

**5. Partner model** (write it as a 6-line function that returns its goal cell).
- onion -> nearest `fill` pot.
- dish -> the cooking or ready pot.
- soup -> the window.
- Empty hands, in order:
  - (a) a soup is cooking or ready **and you hold no dish** -> a dish;
  - (b) a full pot -> start it;
  - (c) otherwise an onion.
- Consequences:
  - **While you hold a dish, it keeps hauling onions.**
  - Empty-handed with a `fill` pot, it WILL bring one more onion.
  - With an onion and no `fill` pot, it stands still until a pot empties.
  - With no reachable target, it paces where it stands.

**6. Relay (separated maps).**
- Onion budget: onions on shared counters + the partner's held onion never exceed what the `fill` pots still need.
- Keep one shared counter free for the dish.
- Dish-hold rule: see the ladder.

**7. Dish logistics (shared maps).**
- `need = sum(3 - onions over fill pots) - your held onion - (1 if the partner holds an onion, or is empty-handed with nothing cooking, ready or full)`.
  - The last term is the onion it is about to fetch.
  - A 4th onion leaves someone holding an onion that cannot be placed, standing in a lane.
- **Last-trip rule:** empty hands and `need <= 0` -> your trip is the dish. Not earlier (except in the pot-side role).
- Dish and soup cooking: stand on the pot pose and wait. You own that cell.
- Empty-handed: never rest on a hot cell.
- Onion and no `fill` pot: put it on a counter near you and carry on.

**8. Movement: three cases, and no STAY on a lane.**
1. A pose-BFS path with the partner's cell blocked exists (and is at most about 4 longer than the free path): take it. Rooms and rings pass this way.
2. **No such path:** the partner is on your only route or on your goal cell. Call `blocked_move` (`snippets/backoff.py`).
   - It returns your own cell: STAY, you are already out of its way.
   - It returns another cell: walk there now, with the partner's cell blocked.
   - It returns None: take the free path's first action.
   - `lanes` = hot + cut cells + the partner's route(s). Pass the partner's goal from concept 5 when you have it.
3. **Lost contention:** you ordered a step into a free cell and did not move (both of you wanted it). STAY once, then re-plan.

- **Every fallback** (navigation returned None, nothing to do, waiting) goes through one `park()`: if your cell is in `lanes`, walk to `refuge`; else STAY. A bare `return STAY` after a failed BFS is how you freeze inside a corridor.
- Passage entry: do not step from a room onto a cut cell while the partner is on a cut cell coming toward you; wait off-lane. If it goes your way, follow **directly behind**. Then you are already in the far room when it turns round, and rooms are where you can pass.

## Decision principles

Decide by what you hold; break ties deterministically (sorted tiles).

- **Soup:** nearest reachable window.
- **Dish:**
  - ready pot -> INTERACT;
  - cooking -> wait on its pose;
  - `full` and the partner not at it -> put the dish on a counter, start the pot, pick the dish up again;
  - otherwise wait beside the pot through `park()`.
- **Onion:** a `fill` pot, fuller first. If none: the supplier uses a shared counter within budget; otherwise a counter near you.
- **Empty hands (second cook),** in order:
  1. start a `full` pot, unless the partner is empty-handed and closer;
  2. dish, if soups (cooking + ready + full) exceed dishes in play or the last-trip rule fires;
  3. onion, if `need > 0`;
  4. `park()`.
- **Supplier, empty hands:**
  - dish, if a partner pot is full, cooking or ready and no dish is in its pipeline;
  - else onions up to the budget;
  - else STAY.
- Wrap the decision in try/except -> STAY, re-raising when `DEBUG`.

**Refinement ladder (one rung per run, after a valid saved run 1; keep a rung only if the score rises).**

- *Relay with 2+ partner pots: dish-hold.* This is the first rung, and it is worth about +1.5 soups. While you hold a dish:
  - **Hold it** (stand at a free shared counter's pose, no INTERACT) while all of these are true:
    - a pot is cooking with `remaining > T`;
    - no pot is ready;
    - another pot is `fill`;
    - onions lie on the shared counters.
  - `T` = the partner's walk from that counter to the pot, plus 5.
  - The partner then keeps moving onions into the second pot instead of standing with the dish.
  - Put the dish down as soon as any condition fails.
- *Everything-crosses passage:* add the passage-entry rule and the partner-goal function, if run 1 lacks them.
- *Ring / open room at 11+:* add the anticipated-onion term of concept 7. One run is enough.
- *Pot-side passage at 5:* stop. Hauling through the passage scored lower every time it was tried.
- *Score 0-3:* no rung. Read the stall trace and fix that cause.

## Common mistakes

- **Banned names:** `dir`, `getattr`, `eval`, `open`, any `__dunder__`.
- **Type slips that burn a run:**
  - `len(pot.onions)`;
  - tuple + int;
  - None arithmetic on `cook_time_remaining`;
  - calling a method in `__init__` before the fields it uses exist.
- Starting a 1-2 onion pot. Guard with `onions == 3`.
- **STAY on a cut or hot cell when blocked** (corridor freeze). Use `blocked_move` / `park()`.
- **Dish too early on an everything-crosses map.** You end up wandering with a dish the pot cannot use.
- **Park target across the map.** Park at the nearest off-lane cell, not at a fixed cell beside the pot.
- Handoff on a counter only you can reach.
- Over-supply: the 4th onion. Count the held and the about-to-be-fetched onions.
- A conflict fix that only filters move actions. The deadlock action is usually STAY.
- Submitting the newest instead of the best version, or submitting after one run when rungs remain.

## Self-check

1. Before each run: `class Policy` and `action` exist, there are no banned names, and you have traced `__init__` and one `action` call on paper for types.
2. `valid=True`, and every validator message is fixed before the next run. The head-on message means your policy freezes in a corridor.
3. **Stall detector, in every dev run.**
   - Keep `sig = (pot states incl. cook time, both held items, delivered)` and a short log of recent lines (t, both positions, both held items, counters, pots, your action).
   - If `DEBUG` and `sig` has been unchanged for 60 steps: `raise RuntimeError` with the last 8 log lines.
   - A healthy run never trips it and scores normally. A deadlock tells you who stands where, without spending an extra run.
   - Set `DEBUG=False` before submitting.
4. Compare with the table.
   - Below the floor: fix the traced cause.
   - Otherwise: do the first applicable rung.
5. Check each branch in your head: does it end in an action or `park()`? Can `park()` ever return STAY on a cut or hot cell? (It must not, except on the pot pose with a dish.)
6. Separated map: the shared-counter list is non-empty and every drop goes to it.
7. Submit the best measured source.

## Tips

1. **Frozen in the corridor (score 0).**
   - Observed: on the map with sources on one side and the pot on the other, you stood in the middle of the passage holding a dish and returning STAY, while the partner paced in front of you for the rest of the episode.
   - Why:
     - Your navigation returned "no path" with the partner's cell blocked, and the fallback was `return STAY`.
     - Your conflict filter only rewrote move actions, so the STAY passed through.
     - Your park cell was beside the pot, on the far side of the partner.
   - Do: "no path because of the partner" means **retreat**.
     - On a lane cell (cut, hot, or on its route), walk back to the nearest pocket off its lanes and wait there.
     - STAY is legal only off-lane.
     - Route every fallback through one `park()` (concept 8, `snippets/backoff.py`).

2. **A rule from the wrong case.**
   - Observed: you fetched a dish first, with 0-1 onions in the pot, on the everything-crosses map.
   - Why: "fetch a dish right away" belongs to the pot-side role, where the dish never enters the passage. Both maps looked like "corridor".
   - Do: decide the case by the reachability test in concept 3, in code. On everything-crosses maps the dish is your last trip (`need <= 0`), never your first.

3. **Runs lost to crashes and to a separate trace run.**
   - Observed:
     - One run died on `len(pot.onions)`.
     - One died on tuple + int in `__init__`.
     - One was spent only to print a trace.
     - That left a single untested fix.
   - Why: there was no paper check of types, and the trace was a separate step.
   - Do: check types before run 1 (concept 1) and build the stall detector into every dev run (Self-check 3).

4. **Submitting an unmeasured fix after only zeros.**
   - Observed: three zeros, then a submitted version "with no measured evidence".
   - Why: there was no positive baseline to fall back on.
   - Do: on a connected map, if run 2 is still below the floor, make the next run the **stand-aside policy**: walk to the nearest cell off all partner lanes and stay there. It should score the floor, so measure it. Then try your fix with the remaining run and submit whichever scored higher.

5. **One run, then submit (relay map at 6).**
   - Observed: you submitted the first relay version "rather than spend runs on untested refinements", with three runs left. It put the dish down the moment it had it.
   - Why: a refinement felt risky. It is not: a rung that scores lower is simply not submitted.
   - Do: after a valid run 1, spend at least one run on the first applicable rung. On a relay with two partner pots that is the dish-hold rule (a few lines in the "holding a dish" branch).

6. **Validator messages (worked; keep doing it).**
   - Observed: you fixed the "stay on the only access cell of a ready pot" message on the ring map before submitting.
   - Why it matters: each message describes a state that really freezes the partner.
   - Do: fix every message before the next run, including the new head-on-in-a-passage one.

7. **Earlier rounds, still true.**
   - Handoffs go only on shared counters.
   - Never idle on a hot cell, except on the pot pose with a dish for a cooking soup.
   - Hold the dish before the pot starts (pot-side role) or arrive with it as the pot fills (last-trip rule), so the partner keeps hauling.
   - A "blocked k steps -> random sidestep" hack undoes itself. Use the retreat rule.
