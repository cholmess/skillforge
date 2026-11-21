# Coordination in multi-agent systems: textbook notes

## Shared goals and interdependence

When several agents share one reward, each agent's best action depends on what the others do. Classic analyses distinguish pooled interdependence, where agents contribute independently to a shared outcome; sequential interdependence, where one agent's output is another's input; and reciprocal interdependence, where agents must continually adapt to each other. Kitchens, assembly lines and warehouses contain all three.

## Conventions

A convention is a regularity in behavior that agents follow because they expect others to follow it too. Driving on one side of the road is the standard example. Conventions solve coordination problems with several equally good equilibria by making one of them salient. In artificial agents, conventions can be designed in advance, learned through repeated interaction, or inferred from a partner's observed behavior.

## Role assignment and task allocation

Many coordination problems become easier once each agent has a role. Static role assignment fixes roles in advance; dynamic assignment reallocates work as the situation changes. Market-based methods such as contract nets let agents bid for tasks; greedy allocation assigns each new task to the agent that can complete it soonest. A common failure is duplicated effort, where two agents pursue the same subtask, and its opposite, where each waits for the other.

## Ad hoc teamwork

In ad hoc teamwork an agent must cooperate with teammates it has not trained with and cannot communicate with. The agent typically maintains a model of each teammate, predicts what they will do next, and chooses actions that complement those predictions. Simple teammate models, such as assuming the partner follows a fixed scripted routine, are often surprisingly effective when the partner really is scripted.

## Producer and consumer pipelines

When one agent produces items that another consumes, a buffer between them decouples their timing. In computing this is the bounded-buffer or producer-consumer problem. A full buffer blocks the producer; an empty buffer starves the consumer. The throughput of a pipeline is limited by its slowest stage, so effort spent speeding up a stage that is not the bottleneck does not increase output.

## Deadlock and livelock

A deadlock occurs when each agent waits for a resource held by another, so that none can proceed. In spatial settings, two robots facing each other in a one-lane corridor are deadlocked if each insists on moving forward. Standard remedies include ordering rules, such as giving priority to the agent with the lower identifier; timeouts, after which an agent backs off; and randomization, where an agent waits a random number of steps before retrying.

A livelock is subtler: agents keep changing state in response to each other, but no progress is made, like two people repeatedly stepping aside in the same direction in a hallway. Random backoff and asymmetric rules break the symmetry that causes livelock.

## Communication

Explicit communication is often unavailable or costly. Agents can still coordinate implicitly by acting predictably, by signalling intentions through their actions, and by reading their partners' intentions from observed movement. Legible motion, moving in ways that make one's goal easy to infer, helps partners plan around you.

## Evaluating cooperative agents

A cooperative agent should be evaluated with the partners it will actually face. Policies that perform well with a copy of themselves can fail badly with a different partner. Robust evaluation varies the partner, the initial conditions and the environment layout.
