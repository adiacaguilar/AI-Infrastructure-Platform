# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). SemVer; pre-1.0 minor versions may break APIs.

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
