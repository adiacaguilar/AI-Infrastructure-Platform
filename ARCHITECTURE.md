# Architecture — AI Infrastructure Platform

> Describes the implementation at **v0.1.0**. Sections marked *Planned* are not implemented.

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
| `cli.py` | `ai-infra plan` |

Dependency direction: `cli → spec → scheduler → model → resources`; `errors` is a leaf.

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
| Tenancy | *Not authenticated.* `tenant` is a label supplied by the caller. Quotas are a fairness mechanism, not a security control, until an authenticated API exists. |

## 8. Operational considerations

- In-memory and single-threaded: callers needing concurrency must serialise access.
- Complexity: `submit` is O(nodes); `tenant_usage` is O(placed workloads) (an index is a planned optimisation).
- Logs: `ai_infra.scheduler` logs placement and rejection with workload/node ids.

## 9. Planned architecture

```mermaid
flowchart LR
    API[HTTP control plane<br/><i>planned</i>] --> S[Scheduler]
    S --> X[Executor interface<br/><i>planned</i>]
    X --> D[Local Docker]
    X --> K[Kubernetes]
    S --> ST[(State store<br/><i>planned</i>)]
```

Decisions: [`docs/design-decisions/`](docs/design-decisions/).
