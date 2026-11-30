# Roadmap

Items move to ✅ only when implemented and tested.

## Phase 1 — Engineering foundation ✅
- ✅ Resource model, admission control, best-fit scheduler, pending queue, plan loader, CLI
- ✅ CI (lint, strict types, tests on 3.12/3.13, build smoke, pip-audit, dependency review, CodeQL)
- ✅ Architecture documentation and ADR

## Phase 2 — Control plane 🔜
- Priority preemption with eviction budgets
- Executor interface + local Docker executor
- Minimal authenticated HTTP API (FastAPI) for submit/release/status

## Phase 3 — Scale ⏳
- Gang scheduling for multi-node training
- Kubernetes executor
- Persistent state and leader election
