# AI Infrastructure Platform

[![CI](https://github.com/adiacaguilar/AI-Infrastructure-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/adiacaguilar/AI-Infrastructure-Platform/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**Resource-aware admission control and placement for AI workloads** — training jobs, inference
replicas and evaluation batches competing for CPU, memory and scarce GPUs across a
heterogeneous cluster.

> **Status: pre-alpha (v0.1.0).** The placement engine is implemented and tested as a library and
> CLI that operates on a declarative cluster plan. It does **not** launch containers or talk to
> Kubernetes yet. See [Implementation status](#implementation-status).

## The engineering problem

AI clusters are expensive, heterogeneous (A100 vs L4 vs CPU-only), and shared between teams.
A placement engine has to:

- never over-commit a node, in any dimension;
- respect hard constraints (GPU model, node labels, cordoned nodes);
- distinguish *"doesn't fit right now"* (queue it) from *"can never fit"* (reject it, now);
- stop CPU work from squatting on GPU nodes while CPU nodes sit idle;
- enforce per-tenant quotas;
- be **deterministic**, so a placement can be reproduced and explained.

## Core capabilities

- **Exact resource accounting** — integer millicores / MiB / GPU counts; arithmetic that can't go negative.
- **Admission control** — quota checks and "could this ever fit anywhere?" rejection.
- **Best-fit placement** with GPU-hoarding penalty and deterministic tie-breaking.
- **Pending queue** drained in priority-then-FIFO order when capacity is released.
- **Validated declarative plans** (JSON) with size limits; DNS-1123 names enforced.
- **CLI**: `ai-infra plan cluster.json` → placements + per-node utilisation.

## Implementation status

| Component | Status |
|---|---|
| Resource model, node/workload schema | ✅ Implemented, tested |
| Admission control (quota, feasibility) | ✅ Implemented, tested |
| Best-fit scheduler, pending queue, release | ✅ Implemented, tested |
| Declarative plan loader + CLI | ✅ Implemented, e2e-tested |
| Preemption of lower-priority work | ⏳ Planned |
| Gang scheduling (multi-node jobs) | ⏳ Planned |
| Executor backends (local Docker, Kubernetes) | ⏳ Planned |
| HTTP control-plane API | ⏳ Planned |

## Architecture

```mermaid
flowchart LR
    Plan[ClusterPlan JSON] -->|validate| CP[ClusterPlan]
    CP --> S[Scheduler]
    W[Workload] -->|submit| S
    S --> A{Admission}
    A -->|quota / infeasible| R[REJECTED]
    A -->|ok| F[Filter → Score → Tie-break]
    F -->|fits| P[PLACED on node]
    F -->|no room now| Q[(Pending queue)]
    Q -->|release + drain_pending| F
```

Details: **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## Technology stack

Python 3.12+ · Pydantic v2 · stdlib · uv · Ruff · mypy (strict) · pytest · GitHub Actions · CodeQL

## Installation

```bash
git clone https://github.com/adiacaguilar/AI-Infrastructure-Platform.git
cd AI-Infrastructure-Platform
uv sync
```

## Quick start

```bash
uv run ai-infra plan examples/cluster.json
```

The example has two CPU nodes, an 8×A100 node and a 4×L4 node. Its output shows the A100 training
job filling the A100 node, the embedding server landing on the L4 node, ETL kept off GPU nodes,
a request for 16 GPUs rejected as infeasible, and an eval job rejected because its tenant has
already used its GPU quota. `--strict` exits non-zero on any rejection (useful in CI for
capacity plans).

## Runnable example

```python
from ai_infra import Node, PlacementStatus, Resources, Scheduler, Workload

scheduler = Scheduler(
    nodes=[
        Node(name="cpu-1", capacity=Resources(cpu_millis=16_000, memory_mib=65_536)),
        Node(
            name="gpu-1",
            capacity=Resources(cpu_millis=32_000, memory_mib=262_144, gpus=8),
            gpu_model="a100",
        ),
    ],
    quotas={"research": Resources(cpu_millis=64_000, memory_mib=524_288, gpus=4)},
)

train = Workload(
    id="train",
    tenant="research",
    gpu_model="a100",
    request=Resources(cpu_millis=8_000, memory_mib=65_536, gpus=4),
)
etl = Workload(id="etl", tenant="data", request=Resources(cpu_millis=4_000, memory_mib=8_192))

assert scheduler.submit(train).node == "gpu-1"
assert scheduler.submit(etl).node == "cpu-1"  # kept off the GPU node
more = Workload(id="more", tenant="research", request=Resources(gpus=1))
assert scheduler.submit(more).status is PlacementStatus.REJECTED  # quota
```

## Testing

```bash
uv run pytest --cov
```

Tests cover over-commit prevention across 20 mixed submissions, best-fit correctness (including
the case where an unrequested dimension would mask the decision), constraint matching, quota
accounting through release, priority/FIFO drain ordering, input validation, and the CLI.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). CI runs format, lint, strict typing, tests on Python
3.12/3.13, wheel build + smoke test, pip-audit, dependency review and CodeQL.

## Roadmap

See [ROADMAP.md](ROADMAP.md).

## Known limitations

- Single-process, in-memory state; no persistence or HA.
- No preemption: a high-priority job waits behind running low-priority work.
- Placement is greedy per submission (not globally optimal); see ADR 0001.
- Resources are CPU, memory and whole GPUs only (no MIG slices, network, or disk).

## Part of a portfolio

One of five independently usable projects (see the [profile README](https://github.com/adiacaguilar)).
This project places workloads; the **Autonomous-Agent-Runtime** and **Unified-AI-Platform**
are examples of workloads it is designed to host.

## Contributing & license

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Apache License 2.0.
