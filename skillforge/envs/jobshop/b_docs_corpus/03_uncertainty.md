# Scheduling under uncertainty: textbook notes

## Sources of uncertainty

Processing times vary because of material differences, operator speed and quality problems. Machine breakdowns interrupt production for random durations. Rush orders and cancellations change the set of jobs. A schedule that is optimal for planned values can become poor once reality deviates from the plan.

## Predictive, reactive and robust approaches

A predictive schedule is computed in advance from expected values. Reactive scheduling makes decisions as events occur, either by dispatching or by repairing a predictive schedule after a disruption. Predictive-reactive approaches combine the two: they plan ahead and reschedule when deviations become large.

Robust scheduling seeks schedules or policies whose quality degrades gracefully under disruptions. Common techniques include inserting slack time into the schedule, favoring decisions that keep options open, and evaluating candidate decisions under several sampled scenarios.

## Breakdowns

With preempt-resume breakdowns, the operation in progress pauses during the repair and continues afterwards, so its completion is delayed by the repair time. Machines with frequent breakdowns effectively have less capacity. Routing urgent work away from unreliable machines is not possible when each operation has a fixed machine, but the order of work on such machines matters more because delays there propagate.

## Bottlenecks

The machine with the highest load relative to its capacity is the bottleneck. The bottleneck's sequence largely determines job completion times, and time lost on the bottleneck is lost for the whole shop. The shifting bottleneck heuristic schedules machines one at a time, starting with the most critical.

## Evaluating policies

Because outcomes are random, a policy should be evaluated on several scenarios. Averages can hide rare but very costly outcomes, so it is useful to look at the spread of results as well. Comparing against simple baselines and against hindsight-optimal schedules on the same scenarios shows how much room for improvement remains.
