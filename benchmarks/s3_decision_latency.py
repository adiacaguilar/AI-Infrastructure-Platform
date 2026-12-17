"""S3. Scheduling decision latency on a 1,523-node production cluster shape.

Times ``Scheduler.submit`` for the first 2,000 pods of the Alibaba 2023 trace (all of them
place, so every decision scans every node). Wall-clock numbers depend on the machine, so this
study is NOT drift-checked in CI; CI only asserts a loose ceiling (``--max-p50-ms``) to catch an
order-of-magnitude regression.

    uv run python benchmarks/s3_decision_latency.py [--max-p50-ms 2.5] [--out NAME]
"""

from __future__ import annotations

import argparse
import platform
import statistics
import sys
import time

from _common import load_nodes, load_pods, write_result

import ai_infra
from ai_infra import Scheduler

PODS, REPEATS = 2_000, 5


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-p50-ms", type=float, default=None)
    ap.add_argument("--out", default=None, help="write results/<OUT>.json")
    args = ap.parse_args()

    nodes, pods = load_nodes(), load_pods()[:PODS]
    p50s, p99s = [], []
    for _ in range(REPEATS):
        s = Scheduler(nodes)
        samples = []
        for pod in pods:
            t0 = time.perf_counter_ns()
            s.submit(pod.workload)
            samples.append((time.perf_counter_ns() - t0) / 1e6)
        p50s.append(statistics.median(samples))
        p99s.append(statistics.quantiles(samples, n=100)[-1])
    result = {
        "ai_infra_version": ai_infra.__version__,
        "nodes": len(nodes),
        "decisions_per_repeat": len(pods),
        "repeats": REPEATS,
        "p50_ms": round(statistics.median(p50s), 3),
        "p99_ms": round(statistics.median(p99s), 3),
        "python": platform.python_version(),
        "machine": f"{platform.system()} {platform.machine()}",
    }
    print(
        f"ai-infra {result['ai_infra_version']}: {result['nodes']} nodes, "
        f"p50 {result['p50_ms']} ms, p99 {result['p99_ms']} ms per decision "
        f"(Python {result['python']}, {result['machine']})"
    )
    if args.out:
        write_result(args.out, result)
    if args.max_p50_ms is not None and result["p50_ms"] > args.max_p50_ms:
        print(f"p50 {result['p50_ms']} ms exceeds ceiling {args.max_p50_ms} ms", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
