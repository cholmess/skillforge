### skill_20261130_194856/SKILL.md

---
name: skill_20261130_194856
description: For grid-world cooperative cooking tasks (Overcooked-style) where you write a policy.py that is scored by ./verify.sh on a development map but must also work on unseen maps. Teaches how to write a layout-driven greedy policy, and above all how to test it on extra maps and against deadlocks before declaring the task done. Apply whenever TASK.md mentions other, hidden, held-out or unseen maps, or when a local PASS is the only evidence you have.
metadata:
  category: overcooked
  base_model: claude-haiku-5-5
  created: 2026-11-30T20:02:19
  trigger_keywords: [overcooked, policy.py, verify.sh, TASK.md, soup, onion, pot, dish, serving, layout, grid, BFS, partner, unseen maps, held-out maps, generalize, cooperative, episode, threshold]
---

# Domain Knowledge

## What went wrong last time

The previous attempt got `PASS` from `./verify.sh` (9.67 soups, threshold 3.5) and still counted as a failure.
The exact reason was not recorded. The evidence points to one cause:

- TASK.md mentions other maps.
- The final report said: "I have not checked it against the other maps the task mentions."
- The policy also contained a guess: "falls back to layout order if a pot has no `pos`". That guess was never tested.

So: **a PASS on the development map is not enough.** You must test on maps you make yourself.

## Common Pitfalls

1. **Stopping at PASS.** `verify.sh` runs only the development map(s). The final grade may use different maps.
2. **Guessing the API.** Do not write fallbacks such as "if the pot has no `pos`, use layout order". Read TASK.md and use the documented fields exactly. If a field is unclear, print one state object and look.
3. **Hidden assumptions about the map.** These break on new maps:
   - exactly one pot, one onion dispenser, one dish dispenser, one serving window
   - both players can reach every tile (some maps split the kitchen into two rooms)
   - corridors wide enough for two players to pass
   - the pot is next to the start position
4. **Treating the partner as a permanent wall.** If BFS blocks the partner's cell and finds no path, the policy may stand still forever. Both players then wait on each other.
5. **Both players doing the same job.** Both fetch a dish for one soup, or both carry onions to a pot that needs one more. One of them then holds a useless item with no place to put it.
6. **Holding the wrong item with no exit.** A player holding a dish when no pot is cooking, or an onion when all pots are full, must have a rule (wait near the target, or put the item on a free counter if TASK.md allows it).
7. **Standing still as the default.** A "stay" action when nothing matches causes zero-score episodes on new maps.
8. **Facing direction.** Interacting usually needs the player to stand on an adjacent walkable tile AND face the target. Moving into a counter usually turns the player without moving. Check TASK.md for the exact rule.
9. **Reading files outside the task folder.** TASK.md forbids it. Do not open the simulator source elsewhere.
10. **Forbidden imports.** Use only the imports TASK.md allows.

## Correct Approach

1. Read TASK.md fully. Write down: the action names, the state fields, the `Layout` fields, the allowed imports, the policy function signature, and every sentence about other maps.
2. Write a policy that computes everything from the `Layout`. No coordinates in the code.
3. Run `./verify.sh`. Get PASS.
4. Build at least 4 extra test maps yourself (list below). Run the policy on each.
5. Fix every map where the score is 0, an error appears, or the players freeze.
6. Run `./verify.sh` again. Report results for all maps.

## Policy design that survives new maps

Use this priority order for each player, every step:

1. Holding a soup → go to the nearest reachable serving tile, face it, interact.
2. Holding a dish → go to the nearest reachable pot that is ready. If none is ready, go next to a pot that is cooking and wait there. If none is cooking, keep the dish and stand out of the way next to the fullest pot.
3. Holding an onion → go to the nearest reachable pot that is not cooking, not ready, and not full.
4. Empty hands:
   a. A full pot that is not cooking → go and start it (only if TASK.md says cooking needs an interact).
   b. A pot is ready or cooking and the partner is not holding a dish → fetch a dish.
   c. Otherwise → fetch an onion.

Add these robustness rules:

- **Reachability.** Run BFS from the player's position over walkable tiles, ignoring the partner. Only choose targets with a reachable adjacent tile. If a target type is unreachable for this player, never choose that job.
- **Split kitchens.** If this player cannot reach a pot but can reach a counter the partner can also reach, pass items over that shared counter (only if TASK.md lets players put items on counters).
- **Role split.** Check what the partner holds and where they head. Do not fetch a dish if the partner already holds one for the same pot. Count onions the partner is carrying when you decide whether a pot still needs onions.
- **Partner blocking.** First plan with the partner's cell blocked. If no path exists, plan again with the partner's cell free and take the first step if it is not the partner's cell.
- **Anti-freeze.** Keep a counter of steps with no position change and no successful interact. When it reaches 3, take a legal move to a different free adjacent tile (pick by `step_number + player_index` so the two players pick differently). Then reset the counter.
- **Tie-break.** When both players want the same tile, the lower player index goes and the other steps aside.
- **Never crash.** Wrap the decision in `try/except` and return a legal move action on error. Zero errors is part of passing.

## Key command patterns

```bash
cat TASK.md
cat verify.sh
ls -la
./verify.sh
python3 -c "import ast,sys; ast.parse(open('policy.py').read()); print('syntax ok')"
grep -nE "^\s*(import|from) " policy.py
grep -nE "\(\s*[0-9]+\s*,\s*[0-9]+\s*\)" policy.py
```

- The last `grep` finds hard-coded coordinates. Direction vectors like `(0, 1)` are fine. Tile positions are not.
- Read `verify.sh` to learn how it loads a map and runs an episode. Copy that call pattern into your own test script `my_maps_test.py` in this folder, using only files in this folder.

## Extra test maps to build

Write them in the same format the development map uses (TASK.md or the map file in this folder shows the format). Make at least these:

1. **Mirrored map.** Flip the development map left-to-right.
2. **Narrow corridor.** One-tile-wide path between the onions and the pot.
3. **Split kitchen.** A counter wall between the two players. Onions on one side, pot and serving on the other.
4. **Two pots, far dispensers.** Two pots and two onion dispensers at opposite corners.
5. **Swapped starts.** Development map with the two start positions swapped.

For each map, print: soups per episode, errors, and the number of steps in which neither player moved or interacted.

## Verification checklist

- [ ] `./verify.sh` prints `PASS`.
- [ ] Every extra map scores more than 0 soups, or you can state why it is impossible on that map.
- [ ] No errors or exceptions on any map.
- [ ] No freeze longer than 10 steps on any map.
- [ ] No hard-coded tile coordinates in `policy.py`.
- [ ] Only allowed imports in `policy.py`.
- [ ] No untested fallback code. Every branch has run at least once in a test.
- [ ] No files outside the task folder were read.

# Step-by-Step

**Warning:** Last time the policy scored 9.67 on `./verify.sh` and the work was still marked failed. The policy was never run on any other map. Do not finish until steps 6 to 9 are done.

1. Run `cat TASK.md`. Read every line.
2. Run `cat verify.sh` and `ls -la`. Find the map file, the simulator entry point, and the threshold.
3. List from TASK.md: actions, state fields, `Layout` fields, allowed imports, rules about other maps. Use these names exactly. Do not guess field names.
4. If any field is unclear, write a 5-line script that runs one step and prints the state. Read the output. Remove guesses from the code.
5. Write `policy.py` with the priority order and robustness rules from Domain Knowledge. Run `./verify.sh` until it prints `PASS`.
6. Create the 5 extra maps listed above in this folder.
7. Write `my_maps_test.py` that runs the policy on each extra map the same way `verify.sh` does. Run it: `python3 my_maps_test.py`.
8. For each map with score 0, an error, or a freeze: print the positions and held items for the first 60 steps. Find the step where progress stops. Fix that rule. Re-run all maps.
9. Run the two `grep` commands from "Key command patterns". Remove hard-coded positions and forbidden imports.
10. Run `./verify.sh` one last time. Confirm `PASS`.
11. Report: the `verify.sh` score, the score on each extra map, and anything still not working. Do not write "should survive" about untested code. Test it or delete it.

If the simulator cannot load custom maps from this folder, say so plainly in the report. Then test what you can: swap the player indices, start the policy from different random seeds, and trace the code by hand for a split-kitchen and a two-pot layout.

# Feedback / Lessons

Rule: A PASS from `./verify.sh` is the minimum, not the finish line, when TASK.md mentions other maps.
Why: The last attempt scored 9.67 against a 3.5 threshold on the development map and still failed. It was never run on another map.
How to apply: Build at least 4 extra maps, run the policy on each, and fix all zero scores, errors and freezes before reporting.

Rule: Never ship a fallback you have not run.
Why: The last policy guessed "use layout order if a pot has no `pos`". An untested guess about the API can silently pick the wrong pot on a new map.
How to apply: Print one real state object. Use the fields you see. Delete branches that never run in your tests.

Rule: Do not assume every tile is reachable by both players.
Why: Unseen maps often split the kitchen or use one-tile corridors. A policy that sends a player to an unreachable pot stands still for the whole episode.
How to apply: Run BFS per player. Choose only reachable targets. Hand items over a shared counter when the rules allow it.

Rule: The partner is a moving obstacle, not a wall.
Why: Blocking the partner's cell in BFS gives "no path" in corridors, and both players wait forever.
How to apply: If the blocked search fails, search again without the partner. Add a stuck counter that forces a sidestep after 3 idle steps. Break ties by player index.

Rule: Split the jobs between the two players.
Why: Two players fetching a dish for one soup leaves one stuck holding a useless item.
How to apply: Check what the partner holds before choosing a job. Count onions in transit when deciding whether a pot needs more.

Rule: Report exactly what was tested.
Why: The last report admitted the other maps were unchecked. That was the gap that mattered.
How to apply: List each map and its score. If something could not be tested, say so and say why.
