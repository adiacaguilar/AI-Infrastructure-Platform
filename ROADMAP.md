# Roadmap

Items move to ✅ only when implemented and tested.

## Phase 1 — Engineering foundation ✅
- ✅ Resource model, admission control, best-fit scheduler, pending queue, plan loader, CLI
- ✅ CI (lint, strict types, tests on 3.12/3.13, build smoke, pip-audit, dependency review, CodeQL)
- ✅ Architecture documentation and ADR

## Phase 2 — Control plane ✅ (v0.2.0)
- ✅ Priority preemption
- ✅ Executor interface; dry-run and local-process executors; controller with reconcile and shutdown
- ✅ Authenticated, tenant-scoped HTTP control plane

## Phase 3 — Scale ✅ (v0.3.0)
- ✅ Gang scheduling (all-or-nothing, spread), in scheduler, controller and API

## Future (unscheduled)
- Container executor with enforced CPU/memory limits; Kubernetes executor
- Persistent state and restart recovery
- Gang-aware preemption; backfill reservations to prevent large-gang starvation
