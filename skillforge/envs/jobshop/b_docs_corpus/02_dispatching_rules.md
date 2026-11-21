# Dispatching rules: textbook notes

A dispatching rule assigns a priority to each waiting job whenever a machine becomes free and starts the job with the highest priority. Rules are fast, easy to explain and robust to disruptions because they react to the current state of the shop. Their performance depends strongly on the objective and on shop conditions.

## Simple rules

First come, first served (FCFS) processes jobs in order of arrival at the machine. It is fair but ignores due dates and processing times.

Shortest processing time (SPT) chooses the operation with the shortest processing time. On a single machine SPT minimizes the mean flow time, and in job shops it keeps queues short, but it can leave long jobs waiting indefinitely.

Weighted shortest processing time (WSPT) chooses the largest ratio of weight to processing time. On a single machine with all jobs available, WSPT minimizes total weighted completion time.

Earliest due date (EDD) chooses the job with the earliest due date. On a single machine EDD minimizes the maximum lateness. It performs well when due dates are loose but can perform poorly under heavy load, because it may favor a job that is already hopelessly late.

Minimum slack (MS) chooses the job with the least slack, where slack is the time until the due date minus the remaining processing time. Slack-based rules look further ahead than EDD because they account for the work still to be done.

Critical ratio (CR) divides the time remaining until the due date by the remaining processing time; a ratio below one means the job is behind schedule.

## Composite rules

Composite rules combine several criteria. The apparent tardiness cost (ATC) rule, proposed by Vepsalainen and Morton, gives each job the priority

    (w / p) * exp( - max(0, d - p - t) / (K * p_avg) )

where w is the weight, p the processing time, d the due date, t the current time and p_avg the average processing time. When a job has plenty of slack, the exponential term is small; as the slack shrinks, the priority approaches the WSPT ratio. The look-ahead parameter K controls how early the rule starts to treat a job as urgent. Typical values lie between 1 and 3 and depend on how tight the due dates are.

The ATCS rule of Lee, Bhaskaran and Pinedo extends ATC with sequence-dependent setups by multiplying by a second factor exp(-s / (K2 * s_avg)), where s is the setup time required to switch to the job and s_avg is the average setup time. A second parameter K2 trades off setup savings against urgency.

In job shops the slack of a job should account for all of its remaining operations, not just the current one, since every later operation must also wait for its machine.

## Choosing parameters

Rule parameters are usually tuned to the shop's load and due-date tightness. Heuristics in the literature relate K to the due-date tightness factor and to the due-date range. Under uncertainty, more conservative settings that treat jobs as urgent earlier are often more robust.

## Limitations

Dispatching rules are myopic: they look at one decision at a time and do not plan ahead. Idling a machine to wait for an urgent job that is about to arrive can be better than starting a less important job immediately, but most rules never idle deliberately. Look-ahead rules and rolling-horizon methods address this.
