# Job-shop scheduling: environment overview

A job shop processes a set of jobs on a set of machines. Each job consists of a sequence of operations, and each operation must be processed on a specific machine for a certain amount of time. The operations of a job must be processed in order: an operation cannot start before the previous operation of the same job has finished. Each machine can process at most one operation at a time, and once an operation has started on a machine it is not interrupted by another operation.

Jobs become available at their release dates and have due dates and weights. The weight expresses how costly it is for the job to be late. If a job completes at time C and its due date is d, its tardiness is max(0, C - d), and the weighted tardiness is the weight times the tardiness. The objective studied here is the total weighted tardiness summed over all jobs, a standard objective in production planning because it penalizes late deliveries in proportion to their importance.

Many shops need setups between operations. A sequence-dependent setup time depends on both the previous and the next operation on a machine, for example because of cleaning or tool changes between product families. Grouping operations of the same family on a machine reduces setup time but can delay urgent jobs of other families.

Real shops are uncertain. Processing times differ from their planned values, and machines break down and must be repaired. In an online setting, decisions are made as the shop runs, using only information that is already known. A dispatching policy decides, whenever a machine becomes available, which of the waiting operations to start next.

The deterministic job-shop problem with weighted tardiness is NP-hard, so exact methods such as mixed-integer programming or constraint programming only scale to small instances within reasonable time. Practical systems rely on dispatching rules, local search and rolling-horizon optimization.
