# Architecture — AI Infrastructure Platform

> Describes the implementation at **v0.4.0**. Sections marked *Planned* are not implemented.

## 1. Purpose and scope

A placement engine: given nodes, quotas and a stream of workload requests, decide for each
workload whether it is **placed** (and where), **pending**, or **rejected**. Executing workloads
(containers, Kubernetes pods) is out of scope for v0.1 and will sit behind an executor interface.

## 2. Components

| Module | Responsibility |
|---|---|
| `resources.py` | `Resources` vector (millicores, MiB, GPUs); exact add/subtract; `fits_within`; share metrics |
| `model.py` | `Node`, `Workload`, `Priority`, `Placement`; schema validation and cross-field rules |
| `scheduler.py` | `Scheduler`: admission, filter, score, tie-break, pending queue, release, utilisation |
| `spec.py` | `ClusterPlan`: declarative JSON input with size limits and uniqueness checks |
| `executors.py` | `Executor` protocol; `DryRunExecutor`; `LocalProcessExecutor` |
| `controller.py` | `Controller`: serialises scheduler + executor actions; reconcile; shutdown |
| `api.py` | FastAPI control plane; token→tenant auth; tenant-scoped endpoints |
| `cli.py` | `ai-infra plan | serve | hash-token` |

Dependency direction: `cli → {api → controller → {scheduler, executors}}, spec → scheduler → model → resources`; `errors` is a leaf. Only `api` imports FastAPI.

## 3. Placement decision

```mermaid
flowchart TD
    S[submit workload] --> D{duplicate id?}
    D -->|yes| RJ1[REJECTED]
    D -->|no| Q{tenant quota<br/>would be exceeded?}
    Q -->|yes| RJ2[REJECTED: quota]
    Q -->|no| E{any schedulable, matching<br/>node with enough *capacity*?}
    E -->|no| RJ3[REJECTED: infeasible]
    E -->|yes| F[filter: matching nodes with enough *free* resources]
    F -->|none| PD[PENDING]
    F -->|some| SC["score = Σ free fraction after placement<br/>+ 1.0 if CPU-only work on a GPU node"]
    SC --> TB[min score, tie-break by node name]
    TB --> PL[PLACED]
```

### Why this scoring
*Best-fit* minimises leftover capacity on the chosen node, keeping large contiguous holes for
large jobs. Summing the per-dimension free fractions (rather than taking the max) prevents an
unrequested, fully-free dimension from masking differences in the requested ones; a regression
test pins this. The GPU penalty (1.0) exceeds the maximum possible difference contributed by the
CPU and memory fractions, so CPU-only work lands on a GPU node only when no CPU node fits.

## 4. State and lifecycle of a workload

```mermaid
stateDiagram-v2
    [*] --> rejected: admission fails
    [*] --> placed: fits now
    [*] --> pending: valid, no room
    pending --> placed: drain_pending()
    pending --> [*]: release()
    placed --> [*]: release()
```

`drain_pending()` retries in **priority (high→low), then submission order**. Lower-priority work
that fits may be placed even if higher-priority work ahead of it still doesn't (no head-of-line
blocking), which is the standard trade-off without preemption.

## 5. Interfaces

Library: `Scheduler.submit(Workload) -> Placement`, `release(id)`, `drain_pending() -> list[Placement]`,
`free(node)`, `tenant_usage(tenant)`, `utilisation()`.

Plan file (see `examples/cluster.json`):

```json
{"nodes": [{"name": "gpu-1", "capacity": {"cpu_millis": 32000, "memory_mib": 262144, "gpus": 8}, "gpu_model": "a100", "labels": {"zone": "a"}}],
 "quotas": {"research": {"gpus": 8}},
 "workloads": [{"id": "train", "tenant": "research", "priority": "high", "request": {"gpus": 8}, "gpu_model": "a100"}]}
```

## 6. Invariants (tested)

1. For every node and dimension, `allocated ≤ capacity` (`free` can never be negative: enforced by the type).
2. Releasing every placed workload restores original free capacity exactly.
3. Tenant usage never exceeds quota at admission time.
4. Identical inputs → identical placements.

## 7. Security boundaries

| Boundary | Trust | Control |
|---|---|---|
| Plan file → `ClusterPlan` | Untrusted | 5 MiB size cap checked before parsing; ≤10 000 nodes/workloads; strict schema, unknown fields rejected; DNS-1123 names |
| Library caller → `Scheduler` | Trusted (in-process) | Pydantic models are validated at construction |
| Tenancy (library / CLI) | Trusted caller | `tenant` is a label supplied by the caller |
| Tenancy (HTTP API) | Untrusted clients | Tenant is **derived from the bearer token**; the request schema has no tenant field (unknown fields → 422); list and cancel are tenant-scoped; another tenant's workload returns the same 404 as a missing one; tokens stored as SHA-256 and compared in constant time against all entries |
| Executed commands | Tenant-supplied argv | Never passed to a shell; minimal environment (no inherited host secrets); **no resource isolation** in the local executor, so only use `--execute` with trusted tenants |

## 8. Operational considerations

- In-memory and single-threaded: callers needing concurrency must serialise access.
- Complexity: `submit` is O(nodes) with no allocation per node (each node's free capacity is cached
  and updated on place/release); `tenant_usage` is O(1) from a per-tenant index (v0.4.0). Measured:
  0.38 ms p50 per decision on 1,523 nodes ([benchmarks/README.md](benchmarks/README.md#s3-decision-latency)).
- Logs: `ai_infra.scheduler` logs placement and rejection with workload/node ids.

## 8b. Preemption, execution and the control plane (v0.2.0)

```mermaid
sequenceDiagram
    participant T as Tenant (bearer token)
    participant A as API
    participant C as Controller (lock)
    participant S as Scheduler
    participant X as Executor
    T->>A: POST /v1/workloads (no tenant field)
    A->>A: sha256(token) vs all hashes → tenant
    A->>C: submit(Workload(tenant=from token))
    C->>S: submit
    S-->>C: Placement(node, preempted=[victims])
    C->>X: stop(victim) for each victim (re-queued in S)
    C->>X: start(workload, node)
    alt start fails
        C->>S: release (no leaked capacity) → REJECTED
    end
    Note over C,X: reconcile(): release exited work, drain queue, start drained work
    Note over A,X: lifespan shutdown → controller.close() → executor stops all children
```

**Preemption choice.** For each node that could host the workload, victims are taken from
strictly-lower-priority work: lowest priority first, then largest, until the workload fits. The
winning plan has the lowest highest-victim priority, then the fewest victims, then the lowest node
name. Admission (quota, feasibility) runs *before* preemption, so preemption can't bypass quotas.

## 8c. Gang scheduling (v0.3.0)

```mermaid
flowchart TD
    G[submit_gang] --> Q{quota for N × request?}
    Q -->|no| R1[REJECTED]
    Q -->|yes| E{fits an empty cluster?<br/>respecting spread + constraints}
    E -->|no| R2[REJECTED: infeasible]
    E -->|yes| P[plan all replicas on a scratch copy of free capacity]
    P -->|any replica fails| PD[PENDING as a unit; nothing reserved]
    P -->|all fit| C[commit every member] --> X[controller starts every member]
    X -->|a start fails| RB[stop started members, release gang → REJECTED]
```

Pending gangs and pending single workloads share one queue, ordered by priority and then
submission order. Gangs are never preempted, and don't preempt others. See ADR 0003.

## 9. Planned architecture

```mermaid
flowchart LR
    API[HTTP control plane] --> S[Scheduler]
    S --> X[Executor interface]
    X --> L[Local process]
    X --> D[Container executor<br/><i>planned</i>]
    X --> K[Kubernetes<br/><i>planned</i>]
    S --> ST[(State store<br/><i>planned</i>)]
```

Decisions: [`docs/design-decisions/`](docs/design-decisions/).
