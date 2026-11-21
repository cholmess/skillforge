# Architectures for reactive agents: textbook notes

## Reactive policies

A reactive policy maps the current observation directly to an action. It keeps little or no internal state and recomputes its decision every step. Reactive policies are simple and robust to surprises, because they never commit to a plan that has become invalid.

## Finite-state machines

A finite-state machine (FSM) gives the agent a small set of modes, such as fetching, carrying or waiting, with rules for switching between them. Each mode has its own simple behavior. FSMs are easy to read and debug. Their weakness is that the number of transitions grows quickly, and a missing transition can leave the agent stuck in a mode forever.

## Behavior trees

Behavior trees organize behavior hierarchically. Leaf nodes are conditions and actions. Sequence nodes run their children in order until one fails; selector nodes try their children in order until one succeeds. Behavior trees are widely used in games and robotics because they make priorities explicit: the first child of a selector is the most important behavior.

## Priority rules and subsumption

In a subsumption architecture, simple behaviors are layered so that higher-priority layers can override lower ones. A practical version is an ordered list of rules: check the most urgent situation first, act if it applies, otherwise fall through to the next rule. The order of the rules encodes the agent's priorities.

## Hierarchical task decomposition

Complex goals can be broken into subgoals, each of which is broken down further until the steps are primitive actions. Hierarchical task networks formalize this. In practice an agent might decide on a high-level task, choose a target location for it, and then use a path planner to produce individual moves.

## Detecting lack of progress

Agents interacting with a changing world should check that their actions are having an effect. Common techniques include counting steps without a change in position or state, remembering the last few positions to detect oscillation, and switching to a fallback behavior when no progress is detected for a while.

## Defensive programming for controllers

A controller that raises an exception or returns an invalid command usually causes a total failure, so control code is written defensively. Handle every case explicitly, including the case where nothing useful can be done; return a safe default action instead of failing; avoid unbounded loops and searches; and validate assumptions about the input rather than relying on them.

## Testing controllers

Run the controller in simulation across several initial conditions and environments, inspect failures, and fix the cause rather than the symptom. Small hand-made test scenarios that isolate one behavior are valuable for finding bugs in mode switching and edge cases.
