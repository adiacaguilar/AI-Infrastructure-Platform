# ADR 0003 — All-or-nothing gangs, planned on scratch capacity

- Status: Accepted
- Date: 2026-11-30

## Context
Multi-replica training jobs are useless until every replica runs. Placing them replica-by-replica
lets a half-placed job hold accelerators indefinitely, and two half-placed jobs can deadlock each other.

## Decision
- A `Gang` is planned by best-fit over a **scratch copy** of free capacity and committed only if every replica fits. Otherwise it waits as a unit and reserves nothing.
- `spread` (default on) allows at most one replica per node, as distributed training expects.
- Gangs that couldn't fit even on an empty cluster are rejected immediately, as for single workloads.
- The controller treats execution the same way: a member that fails to start rolls back the whole gang.
- Gangs neither preempt nor get preempted (yet).

## Alternatives considered
- **Reserve-and-wait** (hold partial capacity until the rest frees up): simpler to fill, but it is exactly the deadlock this ADR avoids.
- **Gang-aware preemption**: valuable, but needs a multi-node victim search; deferred.

## Consequences
Large gangs can wait behind a stream of small jobs (no backfill reservation). Priority ordering
mitigates this, but there is no starvation guarantee.
