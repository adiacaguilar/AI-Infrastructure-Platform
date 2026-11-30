# ADR 0001 — Greedy, deterministic best-fit placement

- Status: Accepted
- Date: 2026-11-30

## Context
Optimal multi-dimensional bin packing is NP-hard. Online schedulers must decide as requests
arrive, and operators must be able to explain any decision.

## Decision
Place each workload on submission using best-fit (minimum summed free-fraction after placement),
a fixed penalty for CPU-only work on GPU nodes, and node-name tie-breaking. Reject immediately
when no node could ever satisfy the request; otherwise queue.

## Alternatives considered
- **Dominant-resource (max) scoring** — rejected: an unrequested dimension masks real differences (pinned by a regression test).
- **Worst-fit / spread** — better for failure isolation of replicas, worse for fragmentation of GPU nodes. Could be offered as a per-workload strategy later.
- **Batch ILP solver** — globally better packing, but adds a heavy dependency and non-obvious decisions; revisit for gang scheduling.

## Consequences
Fast, explainable, reproducible. Not globally optimal; no preemption.
