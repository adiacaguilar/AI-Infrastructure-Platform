# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). SemVer; pre-1.0 minor versions may break APIs.

## [0.4.0] - 2026-12-17
### Added
- `benchmarks/`: S1 packing on the Alibaba 2023 GPU trace (pinned commit, SHA-256 verified) against
  best-fit-without-penalty, first-fit, worst-fit/spread and random-fit; S2 gang vs per-replica
  simulation; S3 decision latency. Results committed in `benchmarks/results/`.
- CI job `benchmarks-reproduce`: re-runs S1 and S2 and fails if results drift; loose latency ceiling.
- Terminal demo (`demo/demo.sh`, `demo/demo.cast`).
- Equivalence test pinning the fast path to the documented scoring rule.
- Release workflow: a `v*` tag builds, tests and creates the GitHub release with wheel and sdist.
### Changed
- Scheduler hot path no longer allocates a validated `Resources` per node per decision; node free
  capacity is cached and `tenant_usage` is indexed. p50 decision latency on 1,523 nodes:
  4.78 ms → 0.38 ms. Placements are identical.

## [0.3.0] - 2026-11-30
### Added
- `Gang`, `GangPlacement`; `Scheduler.submit_gang`, `release_gang`, `pending_gangs`, `gang_tenant`, `gang_members`.
- `Controller.submit_gang` (roll back on any member start failure), `cancel_gang`.
- `POST /v1/gangs`, `DELETE /v1/gangs/{id}` (tenant-scoped).
### Changed
- Pending singles and gangs share one priority-then-FIFO queue.

## [0.2.0] - 2026-11-30
### Added
- Opt-in priority preemption (`Scheduler(preemption=True)`, `Placement.preempted`, `plan --preemption`).
- `Executor` protocol, `DryRunExecutor`, `LocalProcessExecutor`; `Workload.command`.
- `Controller` (submit, cancel, reconcile, close) with a single lock.
- Authenticated HTTP control plane (`api` extra; `ai-infra serve`, `ai-infra hash-token`); tenant derived from token.
- Scheduler helpers `placed_on`, `workload`, `node_of`.
### Fixed (found during development)
- Children of the local executor are reaped and stopped on shutdown (no orphans or zombies).
### Changed
- Test runs treat warnings as errors.

## [0.1.0] - 2026-11-30
### Added
- Resource model, admission control, best-fit scheduler, pending queue, plan loader, CLI.
