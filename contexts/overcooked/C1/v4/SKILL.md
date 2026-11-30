# Overcooked with a scripted greedy partner: skill v4

## Mental model

A soup is a fixed chain: 3x (onion source -> pot), 1x start (empty-handed INTERACT on a pot holding exactly 3), a 20-step cook, 1x (dish source -> pot), 1x (pot -> serving window). The score is the number of chains the team completes in 400 steps, so you optimise **throughput** and **never stalling**.

The partner runs the whole chain alone, greedily and serially. You add value in three ways:

1. Carrying in parallel: the dish trip, a second stream of onions, a second pot.
2. Legs it cannot do across a wall (only you relay over counters).
3. Staying out of its way. It never yields, so every standoff is yours to resolve.

**Floor and target.** The partner alone makes about `400 / (4 * round_trip + 25)` soups, where round_trip is source -> pot -> source in steps. That is the floor. A deadlock scores below it.

| Map type | Floor | Safe run-1 design | Target after refinements |
|---|---|---|---|
| One-wide passage, one pot | 4-5 | 5-7 | 7-9 |
| Small shared room or ring | 6 | 11-12 | 11-13 |
| Both sides self-sufficient | 6 | about 20 | about 20 |
| Counter relay, partner cooks | 0 | 6 | 7-9 |

A score of 0-3, or a spread like (1, 2, 6) between episodes, means a deadlock.

**Baseline first, then rungs.**
- Run 1 is always the **safe design for the topology** (concept 3). Do not put experimental logic in run 1.
- Save the source and score of every run.
- Each later run adds exactly one refinement from the ladder in Decision principles.
- **Submit the saved source with the highest measured score.** If the latest run scored lower than an earlier one, re-submit the earlier source unchanged.
- With this rule a failed refinement costs nothing, so use the runs you have.

## Key concepts

**1. Read everything from the Layout, once.**
- Build `walk` and a tile dict.
- For each non-floor tile `(x, y)`, its access poses are `[((x-dx, y-dy), a) for a, (dx, dy) in DV.items() if (x-dx, y-dy) in walk]`.
- An interaction needs a pose: stand on the cell AND face the tile.
- `hot` = every access cell of a P, O, D or S tile.

**2. Navigate in pose space.** BFS over (cell, facing), where a move either steps or only turns (`snippets/bfs_pose.py`). Goal pose at distance 0 -> INTERACT, else `first[pose]`. Run it with the partner's cell blocked (preferred) and unblocked (fallback and true distance).

**3. Topology decides your role and your run-1 design.** On the first call, flood-fill from both players' positions.

- **Different components (wall between you):** work out who reaches each of O, D, P, S.
  - You reach all four: run the full chain yourself.
  - You reach no pot: you are the **supplier**.
  - **Shared counter (handoff slot)** = an X tile with at least one access cell in YOUR component and at least one in the PARTNER's. Compute this list once. Everything meant for the partner goes on these and nowhere else. "Nearest free counter" is wrong: most counters next to you touch only your side.
- **Same component, open room or ring** (a path around the partner exists): full second cook. You haul onions, apply the last-trip rule (concept 7) and idle through `park()`.
- **Same component, one-wide passage.** Test: some cell on the pot-to-onion route is a cut cell, i.e. with it blocked, `cell_dist` from the pot cell no longer reaches the onion cell. Two cases:
  - *Pot-side case:* you start on the pot's side of the passage, the dish source and the window are on that side too, and the onion source is across. Run 1 is the **pot-side role**: you never enter the passage and the partner hauls every onion.
    - Empty hands: start a `full` pot; otherwise, if nobody holds a dish, fetch one right away, even before the pot is full.
    - Dish, pot not yet cooking: wait on a non-hot cell next to the pot's access cell that is **not in the passage or on the partner's route**.
    - Dish, pot cooking: step onto the pot pose and wait there. Ready: INTERACT.
    - Soup: serve, then fetch the next dish.
  - *Everything-crosses case* (sources on one side, pot on the other): run 1 is the full second cook, with the last-trip rule and the travel order of concept 8.
- Filter every target by "has an access cell in MY component".

**4. Pot states.** Normalise each pot to one of:
- `ready`: pot.ready (note `cooking` is False then).
- `cooking`: pot.cooking; remaining = cook_time_remaining or 20.
- `full`: 3 onions, idle. Needs an empty-handed INTERACT.
- `fill`: fewer than 3, idle. Never INTERACT on it empty-handed.

`cook_time_remaining` is None when not cooking.

**5. Partner model.** Its goal follows from its hands. Code this as a small function that returns its goal cell.
- onion -> nearest `fill` pot.
- dish -> a cooking or ready pot (waits there).
- soup -> serving window.
- empty hands, in order:
  - (a) a soup is cooking or ready **and you are not holding a dish** -> it goes for a dish (dispenser, or a counter it can reach).
  - (b) else a full pot -> start it.
  - (c) else nearest onion (dispenser, or a counter it can reach).
- Consequence of (a): **while you hold a dish, it keeps hauling onions.** If nobody holds a dish, it drops onion work the moment a pot starts cooking.
- No valid target: it idles **where it stands** and paces. Two cases matter.
  - It needs a dish and none is reachable: it ignores onions and other pots until a dish appears.
  - It holds an onion and no pot is `fill`: it can never put the onion down. It waits until a pot empties, or forever if you fed it one onion too many. In this case pass its own cell as its goal.

**6. Handoffs over counters (separated maps).**
- Put onions on the shared counter that minimises the partner's walk to the pot being filled.
- Budget: onions on shared counters + the partner's hand must never exceed what `fill` pots still need. One onion too many leaves it holding an onion it cannot place, and it can then never take a dish.
- **Always keep one shared counter free for the dish.**
- Dish-hold rule (two partner pots): see the ladder and Tip 4.

**7. Dish logistics (shared maps).**
- One dish per cooking/ready/full pot. Count dishes in play: yours, the partner's, on reachable counters.
- **Last-trip rule:** `need = sum(3 - onions over fill pots) - partner's held onion - your held onion - onions staged for it`. When `need <= 0` and you are empty-handed, your next trip carries a dish.
- Dish in hand, soup still cooking: go to the pot pose and wait **on it**. You are the next user of that tile, so you own its access cell.
- Empty-handed: never stand on a pot access cell.
- If you hold an onion and no pot is `fill`: put it on a spare counter near the pot and carry on (start the pot, fetch the dish). Never just wait holding it.

**8. Parking, yielding, corridors.** See `snippets/route.py` and `snippets/yield_gate.py`.
- `park()` is the only way to idle. `avoid = hot | route_cells(partner -> its goal cell)`. If your cell is outside `avoid`, STAY; otherwise walk to `refuge(...)`. Never write a bare `return STAY` in a "nothing to do" branch.
- Travelling to a goal cell, in this order:
  1. The pose-BFS path with the partner's cell blocked exists and is at most 4 longer than the free path: take it. This covers open rooms and rings.
  2. Else call `yield_cell(self, me, pa, my_goal_cell, partner_goal_cell)`. If it returns a cell, walk there (any facing) and STAY on it. This is yield mode with memory: it holds until the partner has passed, with a timeout.
  3. Else (the partner is ahead of you going the same way, or standing at its target): take the free path's first action, but STAY if that cell is the partner's.
- Set `self.yield_t = 0` in `__init__`. Always pass real cells, never None.
- A one-wide passage cannot be passed inside. Wait in a room pocket, then follow the partner.
- Watchdog: count steps since (pots, both held items, delivered) last changed. If 8+ and the partner's last 6 positions cover at most 2 cells, it is waiting on you. Leave its goal cell or route, or supply what it lacks (concept 5).

## Decision principles

Decide by what you hold. Pick among candidate tiles by pose-BFS cost with deterministic tie-breaks (sorted tiles).

- **Soup:** nearest reachable window. If none is reachable, a shared counter.
- **Dish:**
  - ready pot -> go and INTERACT.
  - cooking pot -> go to its pose and wait on it.
  - full pot not started and the partner not about to start it -> put the dish on a spare counter, start the pot, pick the dish up again.
  - no soup coming -> wait beside the pot, off the partner's route.
- **Onion:** a reachable `fill` pot, fuller first. No fillable pot: the supplier puts it on a shared counter within budget; otherwise put it on a spare counter near the pot and move on.
- **Empty hands** (full second cook), in order:
  1. A reachable `full` pot: start it, unless the partner is empty-handed and strictly closer.
  2. Soups (cooking + ready + full) exceed dishes in play, or the last-trip rule fires: get a dish.
  3. `need > 0`: get an onion.
  4. `park()`.
- **Supplier, empty hands:**
  - dish first, if a partner pot has 2+ onions or is full/cooking/ready, no dish is in its pipeline and the reserved slot is free;
  - else onions up to the budget;
  - else STAY.
- **Never wait on the partner without a timeout.**
- Always return a legal action. Wrap the decision in try/except -> STAY, with a `DEBUG` flag that re-raises.

**Refinement ladder (only after a saved, valid run-1 baseline; one rung per run; keep it only if the score rises).**

- *Ring / open room:* add the last-trip rule if it is missing. If you are already at 11+, one extra run is enough.
- *Passage, everything-crosses case:* replace any "blocked for k steps -> sidestep" code with the travel order of concept 8 (partner-goal function + `yield_cell`).
- *Passage, pot-side case:* optional experiment, risky. Haul **one** onion per soup in the partner's slipstream.
  - Enter the passage only directly behind the partner, when it leaves the pot empty-handed.
  - In the far room, step off its return route, pick up, and follow it back.
  - Still be the one who brings the dish.
  - This fell below the baseline when it was tried, so expect to revert.
- *Relay, two or more partner pots:* the dish-hold rule.
  - Have the dish **in your hand** before the pot starts.
  - Keep holding it at the reserved slot's pose while another pot is `fill` and its onions are already on the counters.
  - Put it down when the soup is ready, or `remaining <= partner's walk to the slot + 3`, or no other pot is fillable. With a single pot, that means at once.
- *Any map, score 0-3 or uneven:* no rung. Do a trace run first.

## Common mistakes

- **Banned names:** `dir`, any `__dunder__`, `getattr`, `eval`, `open` fail static_check. Use `d`, `face`, `repr(e)`.
- **File shape:** top-level `class Policy` with `__init__(self, layout)` and a method named exactly `action(self, state, agent_index)`.
- **`None` arithmetic on `cook_time_remaining`**, or assuming `cooking` is True when ready.
- **Starting a 1-2 onion pot:** guard every empty-hand pot INTERACT with `onions == 3`.
- **Handoff on a private counter:** the dish or onion lies on a counter only you can reach, and the partner paces beside a ready soup. Use only the shared-counter list.
- **Experimental design in run 1:** you then have no baseline to fall back on. Run 1 is the safe design.
- **Submitting the newest instead of the best version.**
- **Bare STAY on a hot cell or in a passage.** Use `park()`.
- **One-step sidestep** (`opts[t % len(opts)]` after k blocked steps): it undoes itself. `yield_cell` is the replacement, as a refinement.
- **Two-cell oscillation:** deterministic tie-breaks; keep the previous target unless a new one is better by 2+.
- **Dish race / double dish:** last-trip rule.
- **Over-supply:** count the partner's held onion and the counter onions in `need` on every step.
- **Clogged shared counters:** cap onions and reserve the dish slot.

## Self-check

1. Before every run_dev: the file has `class Policy` and `def action`, no banned names, and `DEBUG=False` unless this is a trace run.
2. `valid=True`, and validator messages are fixed.
3. After run 1, save the source and score. Compare with the table.
   - Below the floor, 0-3, or uneven episodes: the next run is a trace run (item 4).
   - Otherwise try ladder rungs, one per run, while runs remain. Stop when two rungs in a row did not help or the target is reached.
4. Trace run:
   - Log per step: timestep, both positions and held items, counter items, pot states, your action.
   - `raise RuntimeError(log tail)` at about t=150.
   - Read the last 10 lines: who stands still, on which cell, holding what? Where do the items lie, and can the partner reach them?
5. Change only what the trace or the ladder says. If a change leaves the score identical, it did not touch the cause.
6. Separated map, before run 1: check in your head that the shared-counter list is non-empty and that every drop goes to it.
7. Mentally run the other topologies: same room, separated without a pot, separated and self-sufficient, one-wide passage (both cases), two pots. No hard-coded coordinates; every branch ends in an action or `park()`.
8. Per-step cost: about a dozen small BFS runs is fine (60 s for 1200 calls).
9. **Submit the saved version with the highest measured score, never a lower-scoring newer one.**

## Tips

1. **One run, then submit; or an experiment as the first run.**
   - Observed:
     - On three of four maps you ran run_dev once and submitted, even where the score was "about what the partner reaches alone".
     - When you were then pushed to haul across the passage from the pot side as your first design, that map fell from 5 to about 2.
   - Why: first there was no stop rule; then there was no saved baseline to fall back on.
   - Do:
     - Run 1 is the safe design for the topology (concept 3). Save it.
     - Then test ladder rungs one per run.
     - Submit the best measured source. A rung that lowers the score is discarded, not submitted.

2. **Passage maps: choose the role by which side things are on.**
   - Observed:
     - With dish, pot and window on your side and the onions across, the pot-side role scored a steady 5, and hauling scored about 2.
     - With both sources on one side and the pot on the other, the full loop scored 7.
   - Why: in the pot-side case the pot's access cell is the mouth of the passage, so every onion trip of yours meets the partner head-on there. In the everything-crosses case both of you travel the same way and mostly move as a convoy.
   - Do: apply the cut-cell test and the two cases of concept 3. In the pot-side case, wait with the dish off the passage and off the partner's route.

3. **Sidestep without memory.**
   - Observed: "blocked 3 times -> pick `opts[t % len(opts)]`" is still your conflict code on the everything-crosses passage map.
   - Why: it was short to write and the score looked acceptable.
   - Do: as a refinement run, swap it for `snippets/yield_gate.py` plus the partner-goal function (concept 5). Keep the swap only if the score rises.

4. **Relay: items on counters the partner cannot reach, then the serial plateau.**
   - Observed:
     - Your first relay version scored 0. The trace showed a ready soup, a dish on a top-wall counter and an onion on a counter inside your own room, with the partner pacing.
     - After the fix the score stopped at 6 and you submitted.
   - Why:
     - Handoff targets were "a free counter near me", not shared counters.
     - The 6 comes from the partner being serial. You put the dish down as soon as a pot had 2 onions, so it took the dish and stood at the pot for most of the cook instead of filling the second pot.
   - Do:
     - Build the shared-counter list in run 1 (concept 3). That gives the 6 at once.
     - Then spend one run on the dish-hold rule from the ladder.
     - Keep the onion budget exact: a partner left holding an onion with no `fill` pot can never take the dish.

5. **Validator message that did not apply.**
   - Observed: on the separated map the validator kept reporting "you stay on the only access cell of a ready pot" through all four runs, a cell you could never reach.
   - Why: the check built an impossible state. It is fixed and now runs only on connected maps.
   - Do: treat any remaining message as real and fix it before spending the next run.

6. **Idling on the partner's cell (from earlier rounds; still applies).**
   - Observed: a bare STAY on a pot access cell or in a passage made the partner pace forever.
   - Why: the idle branch stayed wherever you happened to be standing.
   - Do: idle only through `park()`. The one legal wait on a hot cell is the pot pose while you hold the dish for a cooking pot.

7. **Waiting with a dish, and the dish race (from earlier rounds).**
   - Observed: both players ran for the dish when cooking started.
   - Why: the partner fetches a dish whenever a soup cooks and you hold none.
   - Do: hold the dish before the pot starts (pot-side role), or arrive with it as the pot fills (last-trip rule). The partner then keeps hauling.

8. **Trace runs work; guessing does not.**
   - Observed: your one trace run this round showed the cause of the 0 at once.
   - Why: the log shows where items lie and who is standing still, which the score alone cannot.
   - Do: keep the habit for any score of 0-3, and include counter items in the log line.
