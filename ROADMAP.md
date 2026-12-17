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

## Phase 4 — Evidence ✅ (v0.4.0)
- ✅ Benchmarks on the public Alibaba 2023 GPU trace (1,523 nodes, 8,152 pods) against four baseline policies
- ✅ Gang vs per-replica simulation; decision-latency benchmark
- ✅ CI re-runs the deterministic benchmarks and fails on drift
- ✅ 12× faster decisions with bit-identical placements

## Future (unscheduled)
- Container executor with enforced CPU/memory limits; Kubernetes executor
- Persistent state and restart recovery
- Gang-aware preemption; backfill reservations to prevent large-gang starvation (S2 shows the long tail)
- Fractional-GPU (sharing) requests, so the full Alibaba trace can be compared against FGD
