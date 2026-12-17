# Measured results

Three studies. Every number below comes from a script in this folder, and the raw output is in
[`results/`](results/). S1 and S2 are deterministic: CI re-runs them on every pull request and
fails if the committed results change. S3 measures wall-clock time, so it depends on the
machine; CI only checks it against a loose ceiling.

```bash
uv run python benchmarks/s1_trace_packing.py      # ~75 s, downloads ~0.6 MB from GitHub once
uv run python benchmarks/s2_gang_vs_naive.py      # ~20 s, seeded simulation
uv run python benchmarks/s3_decision_latency.py   # ~10 s
```

## Data

S1 and S3 use the [Alibaba GPU cluster trace 2023](https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2023)
published with *Beware of Fragmentation* (Weng et al., USENIX ATC '23): **1,523 nodes** of a
production cluster (6,212 GPUs across 7 GPU types, plus 310 CPU-only nodes) and **8,152 pods**
with their CPU, memory and GPU requests. Files are downloaded from a pinned commit (`3858992`)
and verified by SHA-256 (`benchmarks/_common.py`); nothing is vendored.

The trace has one feature ai-infra lacks: 3,078 pods ask for a *fraction* of a GPU (GPU
sharing). ai-infra allocates whole GPUs, so S1 runs twice: once with those pods rounded up to
one GPU (what a whole-GPU scheduler would actually do to them), and once without them.

## S1. Packing a production GPU cluster

Pods are submitted in creation order onto the trace's nodes, with no departures, once per
policy. Every policy runs through the same `Scheduler` (admission, exact integer accounting,
pending queue); only the rule that picks a node among the feasible ones changes
(`benchmarks/_policies.py`). After every run the script asserts that no node is over-committed
in any dimension. None was, in any run.

**Whole-GPU pods only** (5,074 pods; GPU demand 4,355 < 6,212 GPUs, so everything *could* fit):

| policy | GPU pods placed (of 3,986) | multi-GPU pods placed (of 75) | GPUs idle while GPU work waits |
|---|---|---|---|
| **ai-infra** (best-fit + GPU-hoarding penalty) | **3,986** | **75** | **0** |
| best-fit, no penalty (ablation) | 3,986 | 75 | 0 |
| first-fit | 3,986 | 75 | 0 |
| worst-fit / spread (Kubernetes `LeastAllocated`-style) | 3,943 | 32 | 2,189 |
| random-fit (mean of 10 seeds) | 3,982 | 71 | 1,889 |

**All pods, fractional requests rounded up** (8,152 pods; GPU demand 7,433 > 6,212, so the
cluster runs out):

| policy | GPUs allocated | GPU pods placed (of 7,064) | multi-GPU pods placed (of 75) | GPUs idle while GPU work waits |
|---|---|---|---|---|
| **ai-infra** | 99.16% | 5,833 | **61** | 52 |
| best-fit, no penalty (ablation) | 98.81% | 5,812 | 60 | 74 |
| first-fit | 99.45% | 5,851 | 61 | 34 |
| worst-fit / spread | 99.55% | 6,126 | 22 | 28 |
| random-fit (mean of 10 seeds) | 97.20% | 5,785 | 49 | 175 |

**Findings.**

- **Spreading fragments the cluster.** With enough GPUs for every job, spread leaves 43 of the
  75 multi-GPU jobs (the distributed-training-sized ones) waiting while 2,189 GPUs, 35% of the
  cluster, sit idle in pieces too small for them. Best-fit places every job.
- **Under overload, spread "wins" on pod count by starving large jobs.** It places 293 more
  pods than ai-infra, but they are 1-GPU pods: it places 22 multi-GPU jobs against ai-infra's 61.
  Pod count is a misleading metric for an AI cluster.
- **ai-infra is not the best on raw allocation.** First-fit allocates 0.29 points more GPUs under
  overload (99.45% vs 99.16%). A plausible reason, not isolated here: the trace lists most CPU
  nodes first, so first-fit happens to keep CPU pods off GPU nodes. The GPU-hoarding penalty is worth +0.35 points over plain
  best-fit (22 more GPUs in use): real, small.

## S2. Gang scheduling vs. placing replicas one by one

A simulated 16-node cluster (8 GPUs per node, 128 GPUs) receives 30 distributed training jobs
per run, arriving on average one per hour, each with 2–12 replicas that can only start
together and run 2–8 hours. Both modes use the real `Scheduler`; the naive mode submits each
replica as an independent workload, the way a per-pod scheduler does. 500 seeded runs per
variant. **Synthetic workload**: this shows the mechanism, not a production measurement.

| variant | mode | GPU-hours held idle by partly placed jobs, per run | median wait | p95 wait | runs deadlocked |
|---|---|---|---|---|---|
| whole-node replicas (8 GPUs) | **gang** | **0** | **6.0 h** | 41.7 h | 0 / 500 |
| | naive | 1,427 (19% of the 7,547 GPU-hours of useful work) | 18.4 h | 44.6 h | 0 / 500 |
| mixed replicas (2/4/8 GPUs) | **gang** | **0** | **0.1 h** | 14.7 h | 0 / 500 |
| | naive | 725 (17% of useful work) | 4.1 h | 18.5 h | 1 / 500 |

**Findings.** Placing replicas one by one makes jobs hold GPUs they cannot use yet: about a
fifth of the useful GPU time again, wasted, and a 3× longer median wait. Gang scheduling
removes that waste entirely. Permanent deadlock was rare here (1 run in 1,000) because the
queue is strict FIFO and replicas within a job are identical; it is a real but secondary risk.
The tail (p95) improves much less than the median: a gang can be overtaken by smaller gangs
because ai-infra has no reservation or backfill for large jobs (see Limitations).

## S3. Decision latency

Time per `Scheduler.submit` for the first 2,000 trace pods on the 1,523-node cluster (every
decision scans every node). Median of 5 repeats, Intel Xeon @ 2.30 GHz (4 vCPU), Python 3.12.3:

| version | p50 | p99 |
|---|---|---|
| v0.3.0 | 4.78 ms | 6.47 ms |
| **v0.4.0** | **0.38 ms** | **0.57 ms** |

v0.3.0 built a validated Pydantic `Resources` object for every node on every decision.
v0.4.0 keeps each node's free capacity cached and scores with plain integer arithmetic in the
same order, so placements are bit-for-bit identical: `tests/unit/test_fast_path_equivalence.py`
replays thousands of random decisions, with releases, against an independent implementation of the documented rule.
Raw files: [`s3_decision_latency_v0.3.0.json`](results/s3_decision_latency_v0.3.0.json),
[`s3_decision_latency.json`](results/s3_decision_latency.json).

## Limitations

- **No departures in S1.** It measures how well a policy packs an arriving stream, not
  queueing over time. Results depend on arrival order; the trace's own order is used.
- **No GPU sharing.** Fractional-GPU pods are rounded up to a whole GPU or excluded. A
  sharing-aware scheduler (such as the paper's FGD) would place far more of them; ai-infra
  is not compared against FGD for that reason.
- **S2 is synthetic** and models only GPUs, arrivals and durations; there is no network
  topology, no failure, and job sizes and times come from a fixed distribution.
- **Greedy per decision.** No policy here, ai-infra included, looks ahead. Large gangs can be
  overtaken by small ones, which shows up as S2's long tail.
- **S3 is one machine.** Absolute numbers will differ on yours; the 12× ratio between versions
  measured on the same machine is the meaningful part.
