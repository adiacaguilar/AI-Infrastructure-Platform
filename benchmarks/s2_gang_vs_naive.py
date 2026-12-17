"""S2. Gang scheduling vs. placing replicas independently: deadlock and wasted GPU time.

A simulated 16-node cluster (8 GPUs per node, 128 GPUs) receives a stream of distributed
training jobs. Each job has 2-12 replicas of 8 GPUs and can only start when every replica is
running. Two modes, both using the real Scheduler:

- gang:  ``submit_gang`` places all replicas or none (what ai-infra does);
- naive: each replica is submitted as an independent workload (what a per-pod scheduler does).

When a job finishes its capacity is released and the pending queue is drained. A run is
deadlocked when nothing is running, work is waiting, and no further release can ever happen:
partially placed jobs hold GPUs that the other partial jobs need. Synthetic workload, fixed
seeds, so the numbers are exactly reproducible.

    uv run python benchmarks/s2_gang_vs_naive.py
"""

from __future__ import annotations

import heapq
import random
import statistics
from dataclasses import dataclass, field
from typing import Any

from _common import write_result

from ai_infra import Gang, Node, PlacementStatus, Resources, Scheduler, Workload

NODES, GPUS_PER_NODE = 16, 8
JOBS_PER_RUN = 30
SEEDS = range(500)
VARIANTS = {"whole_node_replicas": (8,), "mixed_replica_sizes": (2, 4, 8)}


def replica(gpus: int) -> Resources:
    return Resources(cpu_millis=4_000 * gpus, memory_mib=32_768 * gpus, gpus=gpus)


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    replicas: int
    gpus_per_replica: int
    arrival: float  # hours
    duration: float  # hours


@dataclass(slots=True)
class Outcome:
    completed: int = 0
    deadlocked: bool = False
    held_idle_gpu_hours: float = 0.0  # GPUs held by replicas of jobs that cannot start yet
    busy_gpu_hours: float = 0.0
    makespan: float = 0.0
    waits: list[float] = field(default_factory=list)


def make_jobs(seed: int, replica_gpus: tuple[int, ...]) -> list[Job]:
    rng = random.Random(seed)  # noqa: S311 - simulation
    t, jobs = 0.0, []
    for i in range(JOBS_PER_RUN):
        t += rng.expovariate(1.0)  # one job per hour on average
        replicas, gpus = rng.choice((2, 4, 4, 8, 8, 12)), rng.choice(replica_gpus)
        jobs.append(Job(f"job-{i}", replicas, gpus, t, rng.uniform(2.0, 8.0)))
    return jobs


def cluster() -> list[Node]:
    cap = Resources(cpu_millis=96_000, memory_mib=1_048_576, gpus=GPUS_PER_NODE)
    return [Node(name=f"n{i:02d}", capacity=cap, gpu_model="a100") for i in range(NODES)]


def simulate(jobs: list[Job], *, gang: bool) -> Outcome:
    s = Scheduler(cluster())
    out = Outcome()
    by_id = {j.id: j for j in jobs}
    placed_replicas: dict[str, int] = {j.id: 0 for j in jobs}
    running: set[str] = set()
    events: list[tuple[float, int, str, str]] = [(j.arrival, 1, "arrive", j.id) for j in jobs]
    heapq.heapify(events)
    now = 0.0

    def account(until: float) -> None:
        dt = until - now
        held = sum(
            placed_replicas[j] * by_id[j].gpus_per_replica
            for j in placed_replicas
            if j not in running
        )
        out.held_idle_gpu_hours += dt * held
        out.busy_gpu_hours += dt * sum(
            by_id[j].replicas * by_id[j].gpus_per_replica for j in running
        )

    def start_ready(t: float) -> None:
        for jid, n in placed_replicas.items():
            if jid not in running and n == by_id[jid].replicas:
                running.add(jid)
                out.waits.append(t - by_id[jid].arrival)
                heapq.heappush(events, (t + by_id[jid].duration, 0, "finish", jid))

    def note(placements: list[Any]) -> None:
        for p in placements:
            if p.status is PlacementStatus.PLACED:
                placed_replicas[p.workload_id.rsplit("-", 1)[0]] += 1

    while events:
        t, _, kind, jid = heapq.heappop(events)
        account(t)
        now = t
        job = by_id[jid]
        if kind == "arrive":
            if gang:
                g = Gang(
                    id=jid,
                    tenant="ml",
                    replicas=job.replicas,
                    request=replica(job.gpus_per_replica),
                    spread=job.gpus_per_replica == GPUS_PER_NODE,
                )
                gp = s.submit_gang(g)
                if gp.status is PlacementStatus.PLACED:
                    placed_replicas[jid] = job.replicas
            else:
                for r in range(job.replicas):
                    w = Workload(
                        id=f"{jid}-{r}", tenant="ml", request=replica(job.gpus_per_replica)
                    )
                    note([s.submit(w)])
        else:  # finish
            running.discard(jid)
            out.completed += 1
            out.makespan = t
            placed_replicas[jid] = 0
            if gang:
                s.release_gang(jid)
            else:
                for r in range(job.replicas):
                    s.release(f"{jid}-{r}")
            note(s.drain_pending())
        start_ready(t)

    out.deadlocked = out.completed < len(jobs)
    return out


def summarise(outs: list[Outcome], jobs_per_run: int) -> dict[str, Any]:
    waits = [w for o in outs for w in o.waits]
    return {
        "runs": len(outs),
        "runs_deadlocked": sum(o.deadlocked for o in outs),
        "runs_deadlocked_pct": round(100 * sum(o.deadlocked for o in outs) / len(outs), 1),
        "jobs_completed_pct": round(
            100 * sum(o.completed for o in outs) / (len(outs) * jobs_per_run), 1
        ),
        "gpu_hours_held_idle_by_partial_jobs_per_run": round(
            statistics.fmean(o.held_idle_gpu_hours for o in outs), 1
        ),
        "gpu_hours_running_per_run": round(statistics.fmean(o.busy_gpu_hours for o in outs), 1),
        "median_wait_h": round(statistics.median(waits), 2),
        "p95_wait_h": round(statistics.quantiles(waits, n=20)[-1], 2),
        "max_wait_h": round(max(waits), 2),
    }


def main() -> None:
    payload: dict[str, Any] = {
        "setup": {
            "nodes": NODES,
            "gpus": NODES * GPUS_PER_NODE,
            "jobs_per_run": JOBS_PER_RUN,
            "replicas_per_job": [2, 4, 8, 12],
            "seeds": len(SEEDS),
        },
    }
    for variant, sizes in VARIANTS.items():
        gang_outs, naive_outs = [], []
        for seed in SEEDS:
            jobs = make_jobs(seed, sizes)
            gang_outs.append(simulate(jobs, gang=True))
            naive_outs.append(simulate(jobs, gang=False))
        payload[variant] = {
            "gpus_per_replica": list(sizes),
            "gang": summarise(gang_outs, JOBS_PER_RUN),
            "naive_per_replica": summarise(naive_outs, JOBS_PER_RUN),
        }
        for mode in ("gang", "naive_per_replica"):
            r = payload[variant][mode]
            held = r["gpu_hours_held_idle_by_partial_jobs_per_run"]
            print(
                f"{variant:20} {mode:18} GPU-h held idle/run {held:>7}"
                f" | median wait {r['median_wait_h']:>5} h | p95 {r['p95_wait_h']:>5} h"
                f" | deadlocked {r['runs_deadlocked']}/{r['runs']}"
            )
    write_result("s2_gang_vs_naive", payload)


if __name__ == "__main__":
    main()
