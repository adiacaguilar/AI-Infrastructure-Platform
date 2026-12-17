# AI Infrastructure Platform

[![CI](https://github.com/adiacaguilar/AI-Infrastructure-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/adiacaguilar/AI-Infrastructure-Platform/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**Resource-aware admission control and placement for AI workloads** — training jobs, inference
replicas and evaluation batches competing for CPU, memory and scarce GPUs across a
heterogeneous cluster.

> **Status: pre-alpha (v0.4.0).** Placement, gang scheduling, priority preemption, an executor interface with a local-process
> executor, a controller that keeps scheduling and execution consistent, and an authenticated multi-tenant
> HTTP control plane are implemented and tested. Container/Kubernetes executors are not. See [Implementation status](#implementation-status).

## Measured results

Full methodology, tables and limitations: **[benchmarks/README.md](benchmarks/README.md)**. S1 and
S2 are deterministic; CI re-runs them on every pull request and fails if the numbers drift.

- **On a real 1,523-node GPU cluster, spreading strands a third of the GPUs; best-fit doesn't.**
  Replaying the public Alibaba 2023 trace (6,212 GPUs, 8,152 pods), a Kubernetes-style spread
  policy leaves 43 of 75 multi-GPU jobs waiting while 2,189 GPUs (35%) sit idle in fragments.
  ai-infra's best-fit places all 75, with 0 GPUs idle while work waits.
- **Under overload, ai-infra places 61 of 75 multi-GPU jobs; spread places 22.** Spread wins on
  raw pod count by filling the cluster with 1-GPU pods. ai-infra is *not* best on raw allocation:
  first-fit allocates 0.29 points more GPUs (99.45% vs 99.16%).
- **Gang scheduling removes GPU time wasted on half-placed jobs (19% on top of useful work).** In a 500-run simulation of distributed
  training on 128 GPUs, placing replicas one by one leaves 1,427 GPU-hours per run held by jobs
  that can't start yet, and triples the median wait (18.4 h vs 6.0 h). Gangs waste none.
- **0.38 ms per decision on 1,523 nodes** (p50; was 4.78 ms in v0.3.0), with placements
  bit-for-bit identical to the previous version.

Terminal demo: `asciinema play demo/demo.cast` (script: [`demo/demo.sh`](demo/demo.sh); real commands, real output).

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
- **Gang scheduling**: N replicas placed all-or-nothing (optional one-per-node spread); a gang that can't fully fit reserves nothing; gangs are started (and, on failure, rolled back) as a unit.
- **Priority preemption** (opt-in): evicts the cheapest set of strictly-lower-priority work on one node; victims are re-queued.
- **Executors**: `DryRunExecutor` and `LocalProcessExecutor` (argv only, never a shell; minimal child environment, so host secrets aren't inherited; graceful terminate then kill; reaps children).
- **Controller**: thread-safe; starts placed work, stops preempted victims, releases finished work, drains the queue, and stops everything on shutdown.
- **HTTP control plane** (`api` extra): bearer tokens stored as SHA-256 hashes; **tenant derived from the token**, so a tenant can only see and cancel its own workloads.
- **CLI**: `ai-infra plan cluster.json [--preemption]`, `ai-infra serve`, `ai-infra hash-token`.

## Implementation status

| Component | Status |
|---|---|
| Resource model, node/workload schema | ✅ Implemented, tested |
| Admission control (quota, feasibility) | ✅ Implemented, tested |
| Best-fit scheduler, pending queue, release | ✅ Implemented, tested |
| Declarative plan loader + CLI | ✅ Implemented, e2e-tested |
| Priority preemption | ✅ Implemented, tested |
| Executor interface; dry-run and local-process executors | ✅ Implemented, tested with real subprocesses |
| Controller (start / preempt / reconcile / shutdown) | ✅ Implemented, tested |
| Authenticated multi-tenant HTTP control plane | ✅ Implemented, tested + verified live |
| Gang scheduling: scheduler, controller, `POST /v1/gangs` | ✅ Implemented, tested |
| Benchmarks on a public production trace, re-run in CI | ✅ Implemented (S1, S2 drift-checked; S3 machine-dependent) |
| Container / Kubernetes executors (resource enforcement) | ⏳ Planned |
| Fractional-GPU (sharing) requests | ⏳ Planned |
| Backfill / reservations for large gangs | ⏳ Planned |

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

Python 3.12+ · Pydantic v2 · stdlib · FastAPI + uvicorn (optional `api` extra) · uv · Ruff · mypy (strict) · pytest · GitHub Actions · CodeQL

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

### Control plane

```bash
uv sync --extra api
TOKEN=$(openssl rand -hex 16)
echo "{\"tenants\": {\"research\": \"$(echo $TOKEN | uv run ai-infra hash-token)\"}}" > tenants.json
uv run ai-infra serve examples/cluster.json --tenants tenants.json --preemption --execute
curl -s localhost:8090/v1/workloads -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"id":"job","request":{"cpu_millis":1000},"command":["sleep","30"]}'
```

Verified live on 2026-11-30 with two tenants and real processes:
- a high-priority job preempted another tenant's low-priority job, which was re-queued and automatically restarted when the high-priority job was cancelled;
- a cross-tenant cancel returned 404, and a missing token returned 401;
- on SIGTERM, running children were stopped (1 running before, 0 after).

### Gang scheduling

```bash
curl -s localhost:8090/v1/gangs -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"id":"llm-train","replicas":4,"request":{"gpus":8},"gpu_model":"a100","spread":true}'
```

Distributed training needs every replica running at once. A partially placed job holds GPUs while
it waits for the rest, which wastes capacity and can deadlock the cluster. The scheduler plans
every replica against a scratch copy of free capacity and commits only if all fit. The controller
extends this to execution: if any member fails to start, the members already started are stopped
and the gang's capacity is released.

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

Tests cover over-commit prevention across 20 mixed submissions, equivalence of the fast path with
the documented scoring rule over thousands of random decisions, best-fit correctness (including
the case where an unrequested dimension would mask the decision), constraint matching, quota
accounting through release, priority/FIFO drain ordering, input validation, and the CLI.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). CI runs format, lint, strict typing, tests on Python
3.12/3.13, wheel build + smoke test, benchmark reproduction (fails on drift), pip-audit,
dependency review and CodeQL.

## Roadmap

See [ROADMAP.md](ROADMAP.md).

## Known limitations

- Single-process, in-memory state; no persistence or HA. A restart forgets the queue (running children are stopped on shutdown).
- `LocalProcessExecutor` does not enforce resource requests (no cgroups); that's for container executors.
- Preemption is single-node and immediate (no grace period or eviction budget), and does not consider gangs.
- Placement is greedy per submission (not globally optimal); see ADR 0001.
- Resources are CPU, memory and whole GPUs only (no MIG slices, network, or disk). In the Alibaba trace 3,078 of 8,152 pods ask for a GPU fraction; ai-infra must round them up.
- Large gangs can be overtaken by smaller ones (no reservation/backfill); S2 shows this as a long p95 wait.

## Part of a portfolio

One of five independently usable projects (see the [profile README](https://github.com/adiacaguilar)).
This project places workloads; the **Autonomous-Agent-Runtime** and **Unified-AI-Platform**
are examples of workloads it is designed to host.

## Contributing & license

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Apache License 2.0.
