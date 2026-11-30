# Overcooked: partial status (2026-11-30, run in progress)

No test results yet. Nothing below supports a conclusion about quality or cost of any arm.

## Done

- Preregistration frozen at commit `28e61c2` (1 hidden test room x 3 repeats; arms A, C0, C1 at v1/v3/v5, U, D).
- Dry run of all 7 arm configurations: OK.
- Arm U (Haiku + HKUDS UpSkill): one skill built and validated by UpSkill (attempt 1 of 3),
  imported verbatim into `contexts/overcooked/U/` (11,103 chars).
  - Build cost: 0.79 USD (0.47 Fable 5.2, 0.32 Haiku 5.5), computed from the Claude Code
    transcripts at config prices (`scripts/upskill_kit.py cost`).
  - Audit of the 8 session transcripts: 0 mentions of forbidden material.

## In progress

- Forge, step 4 of 7 in `scripts/run_overcooked.sh`: the teacher (Fable 5.2) is solving the 9
  practice rooms. 3 of 9 finished so far:

  | Practice room | Teacher score (soups/episode) |
  |---|---|
  | oc-practice-02-split | 6.0 |
  | oc-practice-pkg-cramped_room | 11.0 |
  | oc-practice-pkg-coordination_ring | 0.0 |

- API spend in `runs/calls.jsonl` at the time of writing: 14.68 USD (cap 50 USD), all teacher calls.

## Not done

- Skill v1 and mentor rounds (v2 to v5).
- Test on the hidden room for every arm. No arm has a test score.

## Limits to declare

- Arm U's skill comes from one practice room only (`oc-practice-01-ring`); the other three rooms
  were not built for lack of time.
- In that build, UpSkill's teacher and its validation student both started from the policy the
  first Haiku session had already written, so the validation does not show the skill works from
  scratch.
- The first Haiku session on that room passed at once (9.67 against a threshold of 3.5). UpSkill
  treats every input session as a failure, so the skill's diagnosis ("did not test other maps") is
  inferred by the tool, not observed.
- 5 of the teacher's first 9 practice calls hit the 32,000 output-token limit, so those answers
  were probably cut off.
- The PR branch changes shared files to add arm U (`skillforge/arms/`, `skillforge/prereg.py`,
  `skillforge/analysis/build.py`, `skillforge/forge/run_forge.py`). Results belong to the frozen
  commit, not to a later merge with main.
