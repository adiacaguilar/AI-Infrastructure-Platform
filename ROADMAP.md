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

## Phase 3 — Scale 🔜
- Gang scheduling (all-or-nothing placement for multi-node jobs)
- Container executor with enforced CPU/memory limits
- Persistent state; Kubernetes executor
