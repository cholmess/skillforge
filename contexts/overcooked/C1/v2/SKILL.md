# Overcooked with a scripted greedy partner: skill v2

## Mental model

A soup is a fixed chain: 3x (onion source -> pot), 1x start (empty-handed INTERACT on a pot holding exactly 3), a 20-step cook, 1x (dish source -> pot), 1x (pot -> serving window). The score is the number of chains the team completes in 400 steps, so you optimise **throughput** and **never stalling**.

The partner runs the whole chain alone, greedily and serially. You add value in three ways:

1. Parallel work: second carrier, second pot, or the dish trip while it carries onions.
2. Legs it cannot do across a wall (only you relay over counters).
3. Staying out of its way. It never yields, so every standoff is yours to resolve.

**Solo baseline.** The partner alone makes about `400 / (4 * round_trip + 25)` soups, where round_trip is source -> pot -> source in steps (about 4 soups on a long corridor). If you score below that, you are blocking it; this is a deadlock bug, not a tuning problem. A policy that only parks out of the way already earns the baseline.

Rough bands when things work:

| Map type | Soups per episode |
|---|---|
| Long one-wide corridor, one pot | 5-8 |
| Small shared room or ring | 9-12 |
| Both sides self-sufficient | about 20 |
| Counter relay (you supply, partner cooks) | 6-11 |

A score of 0-3, or a spread like (1, 2, 6) between episodes, means a deadlock. The partner un-sticks itself with random moves, so a deadlock looks "intermittent".

Build order: plain greedy state machine + `park()` (concept 8) -> measure -> add one refinement per run.

## Key concepts

**1. Read everything from the Layout, once.** Build `walk`, a tile dict and, for every tile, its access poses (floor cell next to it + facing toward it). See `snippets/layout_scan.py`. An interaction needs a pose: stand on the cell AND face the tile. `hot` = every access cell of a P, O, D or S tile.

**2. Navigate in pose space.** BFS over (cell, facing), where a move either steps or only turns (`snippets/bfs_pose.py`). Goal pose at distance 0 -> INTERACT, else `first[pose]`. Run it with the partner's cell blocked (preferred) and unblocked (fallback and true distance).

**3. Topology decides your role.** On the first call, flood-fill from both players' positions (from `state.players`).
- Same component: shared kitchen. You are a second cook who yields.
- Different components: work out who reaches each of O, D, P, S. If you reach all four, run the full chain. If you reach no pot, you are the **supplier** over shared counters (X tiles with an access cell in both components). Any leg one player cannot do end-to-end is relayed by you.
- Filter every target by "has an access cell in MY component".

**4. Pot states.** Normalise each pot to `ready` (pot.ready), `cooking` (pot.cooking; remaining = cook_time_remaining or 20), `full` (3 onions, idle: needs an empty-handed INTERACT) or `fill` (<3, idle). `cook_time_remaining` is None when not cooking; a ready pot has `cooking=False`. Never INTERACT empty-handed on a `fill` pot.

**5. Partner model.** Its goal follows from its hands. Use this to predict where it walks.
- onion -> nearest `fill` pot
- dish -> a cooking or ready pot (waits there)
- soup -> serving window
- empty hands: (a) a soup is cooking or ready **and you are not holding a dish** -> it goes for a dish, however far; (b) else a full pot -> start it; (c) else nearest onion (dispenser, or one lying on a counter it can reach).
- Consequence of (a): **while you hold a dish, it keeps hauling onions.** If nobody holds a dish, it drops onion work the moment a pot starts cooking.
- With no valid target (onion but no `fill` pot; needs a dish and none reachable) it paces between two cells and does nothing else useful, not even filling another pot. Pacing means it is waiting for something only you can change: you are on its cell, or it needs a dish, or a pot must be emptied.

**6. Handoffs over counters (separated maps).**
- Put onions on the shared counter that minimises the partner's walk to the pot being filled, not the one nearest to you.
- Budget: onions in the pipeline (pots + shared counters + its hand + yours) must not exceed what fillable pots need. **Always keep one shared counter free for a dish.**
- Counters only you reach are free staging space.

**7. Dish logistics.**
- One dish per cooking/ready/full pot. Count dishes in play: yours, the partner's, on reachable counters.
- **Last-trip rule:** compute `need = sum(3 - onions over fill pots) - partner's held onion - your held onion - onions already staged for it`. When `need <= 0` and you are empty-handed, your next trip carries a dish, not an onion and not nothing.
- Dish in hand, soup still cooking: go to the pot pose and wait **on it** (STAY; INTERACT once ready). You are the next user of that tile, so you own its access cell. If you wait beside it, the partner may arrive with an onion it cannot place and squat there.
- Empty-handed: never stand on a pot access cell.

**8. Parking, yielding, corridors.** See `snippets/route.py`.
- `park()`: the only way to idle. `avoid = hot | route_cells(partner -> its predicted goal cell)`. If your cell is outside `avoid`, STAY. Otherwise walk to `refuge(...)`. Never write a bare `return STAY` in a "nothing to do" branch.
- Travelling to a goal, in this order:
  1. A pose-BFS path that avoids the partner's cell and its predicted route, and is at most about 4 longer than the free path: take it (lane discipline; on rings this goes the other way round).
  2. Else if `head_on(...)` is true: enter **yield mode**. Walk to `refuge(walk, me, partner, avoid)`, STAY there, and leave yield mode only when `head_on` becomes false (it has passed you) or after about 12 steps.
  3. Else a path avoiding only the partner's cell: take it.
  4. Else the partner is ahead of you on your only route (same direction, or standing at its target): take the free path's first action, but STAY if that cell is the partner's.
- Yield mode is memory (`self.yielding`, `self.yield_t`). Without it you step off the lane, see the lane free, step back and block again.
- A one-wide corridor cannot be passed. Rule 2 run *before entering* keeps you in a room pocket while the partner comes through. Refinement: if the partner is within 2 steps of its current goal, predict its next goal (after picking an onion: the pot) and use that route.
- Progress watchdog: count steps since (pots, your held, partner held, delivered) last changed, and whether the partner's last 6 positions cover at most 2 cells. Exact "nothing changed" signatures miss a pacing partner, and a watchdog that only overrides move actions misses your own STAY. If the partner paces for 6+ steps: park if you are on a hot cell or its route; otherwise supply what it lacks (concept 5).

## Decision principles

Decide by what you hold. Pick among candidate tiles by pose-BFS cost with deterministic tie-breaks (sorted tiles).

- **Soup:** nearest reachable window. If none is reachable, a shared counter.
- **Dish:** ready pot -> go and INTERACT. Cooking pot -> go to its pose and wait on it. Full pot not yet started and partner not about to start it -> wait next to the pose a few steps, then put the dish on a spare counter, start the pot, pick the dish up again. No soup coming at all -> after a timeout, drop the dish on a counter that is not a handoff slot.
- **Onion:** a reachable `fill` pot, fuller first. Skip a pot the partner's onion completes first if another exists. No fillable pot: the supplier puts it on a shared counter within budget; otherwise put it on a spare counter near the pot and move on.
- **Empty hands**, in order:
  1. A reachable `full` pot: start it, unless the partner is empty-handed and strictly closer.
  2. Soups (cooking + ready + full) exceed dishes in play, or the last-trip rule fires: get a dish. If a soup is already cooking and the partner is empty-handed and clearly closer to the dish than you, let it; then do onions only if a `fill` pot exists, else `park()`.
  3. `need > 0`: get an onion.
  4. `park()`.
- **Supplier, empty hands:** dish first if a partner pot is full/cooking/ready and no dish is in its pipeline and a shared slot is free; else onions up to the budget; else STAY (walls separate you, so no parking needed).
- **Two pots:** keep the second filling while the first cooks. Holding the dish yourself is what lets the partner keep filling.
- **Never wait on the partner without a timeout.**
- Always return a legal action. Wrap the decision in try/except -> STAY, with a `DEBUG` flag that re-raises.

## Common mistakes

- **Banned names:** `dir`, any `__dunder__`, `getattr`, `eval`, `open` fail static_check. Use `d`, `face`, `repr(e)`.
- **File shape:** top-level `class Policy` with `__init__(self, layout)` and a method named exactly `action(self, state, agent_index)`. A helper called `act`/`_act` is not enough.
- **`None` arithmetic on `cook_time_remaining`**, or assuming `cooking` is True when ready.
- **Starting a 1-2 onion pot:** guard every empty-hand pot INTERACT with `onions == 3`.
- **Bare STAY on a hot cell or in a corridor:** the partner bumps or paces forever. Use `park()`.
- **One-step sidestep** (`opts[salt % len(opts)]`): it undoes itself on the next step. Use refuge + yield mode.
- **Two-cell oscillation:** target flips between equal options, or blocked/unblocked plans disagree. Use deterministic tie-breaks and keep the previous target unless a new one is better by 2+.
- **Dish race / double dish:** both run to the dish dispenser when cooking starts. Apply the last-trip rule and the closer-carrier rule.
- **Fourth onion:** re-evaluate the target each step, counting the partner's held onion.
- **Clogged shared counters:** all slots hold onions, the soup is ready, the partner paces. Cap onions and reserve the dish slot.
- **Swallowed crashes:** a blanket try/except -> STAY hides a bug as a low score. Develop with DEBUG re-raise.

## Self-check

1. Before every run_dev: the file has `class Policy` and `def action`, no banned names, and `DEBUG=False` unless this is a trace run. Dev runs are few; do not spend one on a typo.
2. `valid=True`, and every validator message is fixed. The validator also tests whether you sit still, empty-handed, on a pot's only access cell while the partner holds a dish.
3. Compare the score with the solo baseline and the band. If it is below the band, or the episodes differ by more than about 1, the **next** run is a trace run: log per step (timestep, both positions and held items, pot states, your action) and `raise RuntimeError(log tail)` at about t=150. Read the last 10 lines: who is standing still, on which cell, holding what?
4. Change only what the trace shows. If a change leaves the score identical, it did not touch the cause.
5. Mentally run the other topologies: same room, separated without a pot, separated and self-sufficient, one-wide corridor, two pots. No hard-coded coordinates; every target filtered by reachability; every branch ends in an action or `park()`.
6. Per-step cost: a handful of BFS runs is fine (60 s for 1200 calls).
7. Submit the best-scoring measured version, not the newest.

## Tips

1. **Idling on the partner's cell.**
   - Observed: on a corridor map you stood empty-handed on the pot's only access cell with the pot at 2 onions while the partner paced behind you holding the third. On the other corridor map the "nothing to do" branch was a bare `return STAY`, and the score (1-2) was below what the partner makes alone.
   - Why: the idle branch returned STAY wherever you happened to be. The stuck override fired only when your action was a move, and the "unchanged signature" test never fires while the partner paces or a pot counts down.
   - Do: route every idle through `park()` (concept 8) and add the progress watchdog. The one legal wait on a hot cell is the pot pose while you hold the dish for that pot.

2. **Head-on standoffs resolved by a one-cell back-off.**
   - Observed: both of you hauled through a one-wide corridor. After 4 frozen steps you stepped back one cell, then walked straight back into the partner; repeated, this cost 20-30 steps per meeting.
   - Why: the sidestep had no memory and no notion of where the partner was going.
   - Do: predict its goal (concept 5), compute its route, and use the four-step travel order with yield mode. Check `head_on` before entering a narrow passage, not after colliding. Stay in the refuge until it has passed.

3. **Waiting beside the pot with a dish, and the dish race.**
   - Observed: with the dish in hand you waited on a neighbour of the pot's access cell, leaving the cell free for a partner whose onion could not be placed. When cooking started without a dish in your hand, both of you ran to the far dish dispenser, and you then idled on its return path.
   - Why: you treated the access cell as something to keep clear in all cases, and ignored that the partner fetches a dish whenever a soup cooks and you hold none.
   - Do: the next user of a tile owns its access cell. Apply the last-trip rule so you arrive with the dish as the pot fills; the partner then keeps hauling onions.

4. **Relay maps: clogging, then a plateau.**
   - Observed: first all shared counters filled with onions while a soup sat ready with no dish slot (score 0.33). After the fix the score plateaued at 6.
   - Why: the budget rule was skipped at first. The plateau comes from the partner being serial: once a pot cooks and a dish lies on the counter, it takes the dish and waits at the pot instead of filling the second pot.
   - Do: enforce the onion cap and the reserved dish slot from the first version. Then test one refinement with one run. When a partner pot starts cooking and a second pot is fillable, stock the other shared counters with onions, take a dish and **hold it**; put it on the reserved slot when `remaining <= partner's walk to that counter + 3` (or at once if the soup is ready). Keep the change only if the score rises.

5. **Dev runs wasted.**
   - Observed: one run was lost to a file without a top-level `Policy`, one to a class without `action`, and on one map three runs returned the identical score with no trace taken.
   - Why: no pre-flight check, and tweaks made by guessing.
   - Do: follow Self-check 1 and 3. The two maps where you took a trace went from about 1 to 6 in one fix; the map without a trace stayed broken.

6. **Too many roles on a contested route.**
   - Observed: on the one-pot corridor maps you ran the same full loop as the partner, so you met it every cycle.
   - Why: "second greedy cook" was applied without checking that the route can hold two.
   - Do: when a single one-wide passage joins sources and pot, first measure the low-contention split: you take the dish, plating and serving plus any leg that stays on your side of the passage, and the partner hauls. Add your own hauling only together with the yield protocol, and only if it measures better.
