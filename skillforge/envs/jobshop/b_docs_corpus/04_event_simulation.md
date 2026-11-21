# Discrete-event simulation of production systems: textbook notes

A discrete-event simulation models a system as a sequence of events that occur at specific times, such as job arrivals, operation completions, machine failures and repairs. Between events the state does not change, so the simulation jumps from one event to the next.

The core data structure is the event list, often a priority queue ordered by time. The simulation repeatedly removes the earliest event, updates the state, and schedules new events that follow from it. For example, starting an operation schedules its completion event.

Dispatching decisions in a simulated shop are usually taken at the moments when a machine becomes free or when a new job arrives at an idle machine. A dispatching policy is a function from the current state to a decision. Because it only sees the current state, it can be used both in simulation and in a real shop.

When several machines become free at the same time, the order in which they are considered matters, because a job chosen for one machine is no longer available to another. Simulators fix a rule for this, for example processing machines in index order.

Simulation results depend on random numbers. Using common random numbers, the same random draws for every policy being compared, makes comparisons between policies more precise because differences are not masked by different random outcomes.
