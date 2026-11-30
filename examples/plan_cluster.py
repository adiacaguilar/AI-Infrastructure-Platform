"""Load the example cluster plan, schedule it, then release capacity and drain the queue.

uv run python examples/plan_cluster.py
"""

import pathlib

from ai_infra import ClusterPlan, Resources, Workload

plan = ClusterPlan.load(pathlib.Path(__file__).with_name("cluster.json"))
placements, scheduler = plan.run()

for p in placements:
    print(f"{p.workload_id:<12} {p.status:<9} {p.node or '-':<12} {p.reason or ''}")

# Fill the remaining L4 GPUs, queue one more job, then free capacity and drain.
scheduler.submit(Workload(id="infer-a", tenant="product", request=Resources(gpus=3)))
queued = scheduler.submit(Workload(id="infer-b", tenant="product", request=Resources(gpus=1)))
print(f"\ninfer-b: {queued.status} ({queued.reason})")
scheduler.release("serve-embed")
for p in scheduler.drain_pending():
    print(f"drained: {p.workload_id} -> {p.node}")

print("\nutilisation:", {k: round(v, 2) for k, v in scheduler.utilisation().items()})
