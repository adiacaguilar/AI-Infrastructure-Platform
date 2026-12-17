"""S1. Packing a production GPU cluster: placement policy vs. GPUs actually allocated.

Replays the 8,152 pods of the Alibaba 2023 GPU trace, in creation order, onto its 1,523 nodes
(6,212 GPUs) with no departures, once per placement policy. Total GPU demand exceeds the cluster,
so policies differ in how much useful work they fit before capacity fragments. Every policy runs
through the same Scheduler (admission, exact accounting, queue); only the node choice differs.

    uv run python benchmarks/s1_trace_packing.py
"""

from __future__ import annotations

import statistics
from collections.abc import Callable
from typing import Any

from _common import TracePod, load_nodes, load_pods, write_result
from _policies import PolicyScheduler, best_fit_no_penalty, first_fit, random_fit, worst_fit

from ai_infra import Node, PlacementStatus, Resources, Scheduler

RANDOM_SEEDS = range(10)


def replay(
    make: Callable[[list[Node]], Scheduler], nodes: list[Node], pods: list[TracePod]
) -> dict[str, Any]:
    s = make(nodes)
    first_gpu_wait: int | None = None
    pending_gpu: list[Resources] = []
    for i, pod in enumerate(pods):
        p = s.submit(pod.workload)
        if p.status is PlacementStatus.REJECTED:
            raise AssertionError(f"{pod.workload.id} rejected: {p.reason}")
        if p.status is PlacementStatus.PENDING and pod.workload.request.gpus:
            pending_gpu.append(pod.workload.request)
            if first_gpu_wait is None:
                first_gpu_wait = i

    # Invariant: no node over-committed in any dimension.
    for n in nodes:
        if not s._nodes[n.name].allocated.fits_within(n.capacity):
            raise AssertionError(f"over-commit on {n.name}")

    cap_gpus = sum(n.capacity.gpus for n in nodes)
    free_gpus = blocked_by_cpu_mem = 0
    for n in nodes:
        f = s.free(n.name)
        if not f.gpus:
            continue
        free_gpus += f.gpus
        if any(r.gpus <= f.gpus for r in pending_gpu):
            blocked_by_cpu_mem += f.gpus  # enough GPUs here for a waiting pod; CPU/memory are not
    gpu_pods = [p for p in pods if p.workload.request.gpus]
    placed = {w for w in (p.workload.id for p in pods) if s.node_of(w) is not None}
    gpus_alloc = cap_gpus - free_gpus
    return {
        "gpu_pods_placed": sum(p.workload.id in placed for p in gpu_pods),
        "gpu_pods_total": len(gpu_pods),
        "multi_gpu_pods_placed": sum(
            p.workload.id in placed for p in gpu_pods if p.workload.request.gpus > 1
        ),
        "multi_gpu_pods_total": sum(1 for p in gpu_pods if p.workload.request.gpus > 1),
        "cpu_pods_placed": sum(
            p.workload.id in placed for p in pods if not p.workload.request.gpus
        ),
        "cpu_pods_total": len(pods) - len(gpu_pods),
        "gpus_allocated": gpus_alloc,
        "gpu_allocation_pct": round(100 * gpus_alloc / cap_gpus, 2),
        "idle_gpus_while_gpu_work_waits": free_gpus if pending_gpu else 0,
        "idle_gpus_blocked_by_cpu_or_memory": blocked_by_cpu_mem if pending_gpu else 0,
        "first_gpu_pod_to_wait": first_gpu_wait,
    }


POLICIES: dict[str, Callable[[list[Node]], Scheduler]] = {
    "ai-infra (best-fit + GPU-hoarding penalty)": Scheduler,
    "best-fit, no penalty (ablation)": lambda n: PolicyScheduler(n, best_fit_no_penalty),
    "first-fit": lambda n: PolicyScheduler(n, first_fit),
    "worst-fit / spread": lambda n: PolicyScheduler(n, worst_fit),
}


def _random_policy(seed: int) -> Callable[[list[Node]], Scheduler]:
    return lambda n: PolicyScheduler(n, random_fit(seed))


def study(nodes: list[Node], pods: list[TracePod]) -> dict[str, Any]:
    out: dict[str, Any] = {name: replay(make, nodes, pods) for name, make in POLICIES.items()}
    runs = [replay(_random_policy(sd), nodes, pods) for sd in RANDOM_SEEDS]
    out[f"random-fit (mean of {len(runs)} seeds)"] = {
        k: round(statistics.fmean(r[k] for r in runs), 1)
        for k in runs[0]
        if k != "first_gpu_pod_to_wait"
    }
    out[f"random-fit (mean of {len(runs)} seeds)"]["gpus_allocated_min_max"] = [
        min(r["gpus_allocated"] for r in runs),
        max(r["gpus_allocated"] for r in runs),
    ]
    return out


def main() -> None:
    nodes, pods = load_nodes(), load_pods()
    whole = [p for p in pods if p.gpu_milli == 0 or p.gpu_milli % 1000 == 0]
    payload: dict[str, Any] = {
        "trace": "alibaba/clusterdata cluster-trace-gpu-v2023 (openb), pinned commit",
        "cluster": {
            "nodes": len(nodes),
            "gpu_nodes": sum(1 for n in nodes if n.capacity.gpus),
            "gpus": sum(n.capacity.gpus for n in nodes),
        },
        "all_pods": {
            "pods": len(pods),
            "fractional_gpu_pods_rounded_up": len(pods) - len(whole),
            "gpu_demand": sum(p.workload.request.gpus for p in pods),
            "policies": study(nodes, pods),
        },
        "whole_gpu_pods_only": {
            "pods": len(whole),
            "gpu_demand": sum(p.workload.request.gpus for p in whole),
            "policies": study(nodes, whole),
        },
    }
    write_result("s1_trace_packing", payload)
    for variant in ("all_pods", "whole_gpu_pods_only"):
        v = payload[variant]
        print(
            f"\n{variant}: {v['pods']} pods, "
            f"GPU demand {v['gpu_demand']} vs {payload['cluster']['gpus']} GPUs"
        )
        print(
            f"{'policy':45} {'GPU pods placed':>16} {'GPU alloc %':>11} "
            f"{'idle GPUs, work waiting':>24} {'multi-GPU placed':>17}"
        )
        for name, r in v["policies"].items():
            print(
                f"{name:45} {r['gpu_pods_placed']:>16} {r['gpu_allocation_pct']:>11} "
                f"{r['idle_gpus_while_gpu_work_waits']:>24} {r['multi_gpu_pods_placed']:>17}"
            )


if __name__ == "__main__":
    main()
