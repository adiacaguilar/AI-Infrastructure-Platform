import pytest

from ai_infra import DuplicateNodeError, PlacementStatus, Priority, Scheduler, UnknownWorkloadError
from tests.conftest import node, res, wl

PLACED, PENDING, REJECTED = (
    PlacementStatus.PLACED,
    PlacementStatus.PENDING,
    PlacementStatus.REJECTED,
)


def test_best_fit_prefers_the_tightest_node() -> None:
    s = Scheduler([node("big", cpu=16000), node("small", cpu=4000)])
    assert s.submit(wl("w", cpu=3000)).node == "small"
    assert s.submit(wl("x", cpu=3000)).node == "big"  # small no longer fits


def test_ties_break_by_node_name_for_determinism() -> None:
    s = Scheduler([node("b"), node("a"), node("c")])
    assert s.submit(wl("w", cpu=1000)).node == "a"


def test_best_fit_is_not_masked_by_an_untouched_dimension() -> None:
    # Memory is unrequested and fully free on both nodes; CPU fit must still decide.
    s = Scheduler([node("loose", cpu=16000, mem=8192), node("tight", cpu=3000, mem=8192)])
    assert s.submit(wl("w", cpu=3000)).node == "tight"


def test_total_share_sums_dimensions() -> None:
    assert res(500, 250).total_share(res(1000, 1000)) == 0.75


def test_cpu_work_avoids_gpu_nodes_when_possible() -> None:
    s = Scheduler([node("gpu", cpu=4000, gpu=8), node("cpu", cpu=64000)])
    assert s.submit(wl("etl", cpu=2000)).node == "cpu"


def test_cpu_work_uses_gpu_node_rather_than_waiting() -> None:
    s = Scheduler([node("gpu", cpu=4000, gpu=8)])
    assert s.submit(wl("etl", cpu=2000)).node == "gpu"


def test_gpu_model_and_selector_constraints() -> None:
    s = Scheduler(
        [
            node("a100", gpu=8, gpu_model="a100", labels={"zone": "a"}),
            node("l4", gpu=4, gpu_model="l4", labels={"zone": "b"}),
        ]
    )
    assert s.submit(wl("t", gpu=2, gpu_model="l4")).node == "l4"
    assert s.submit(wl("u", gpu=1, node_selector={"zone": "a"})).node == "a100"
    rejected = s.submit(wl("v", gpu=1, gpu_model="h100"))
    assert (rejected.status, rejected.reason) == (REJECTED, "no node can satisfy this request")


def test_request_larger_than_any_node_is_rejected_not_pending() -> None:
    s = Scheduler([node("n", cpu=4000)])
    assert s.submit(wl("w", cpu=8000)).status is REJECTED
    assert s.pending == []


def test_unschedulable_nodes_are_ignored() -> None:
    s = Scheduler([node("cordoned", schedulable=False)])
    assert s.submit(wl("w", cpu=1)).status is REJECTED


def test_full_cluster_queues_then_drains_on_release() -> None:
    s = Scheduler([node("n", cpu=4000)])
    assert s.submit(wl("a", cpu=4000)).status is PLACED
    p = s.submit(wl("b", cpu=2000))
    assert (p.status, p.reason) == (PENDING, "insufficient free capacity")
    assert s.drain_pending() == []
    s.release("a")
    drained = s.drain_pending()
    assert [(d.workload_id, d.node) for d in drained] == [("b", "n")]
    assert s.pending == []


def test_drain_order_is_priority_then_fifo() -> None:
    s = Scheduler([node("n", cpu=4000)])
    s.submit(wl("blocker", cpu=4000))
    s.submit(wl("low", cpu=2000, priority=Priority.LOW))
    s.submit(wl("normal-1", cpu=2000))
    s.submit(wl("high", cpu=2000, priority=Priority.HIGH))
    s.submit(wl("normal-2", cpu=2000))
    s.release("blocker")
    assert [p.workload_id for p in s.drain_pending()] == ["high", "normal-1"]
    assert s.pending == ["low", "normal-2"]


def test_capacity_accounting_never_overcommits() -> None:
    s = Scheduler([node("n", cpu=10000, mem=10000, gpu=4)])
    for i in range(20):
        s.submit(wl(f"w{i}", cpu=700, mem=900, gpu=i % 2))
    free = s.free("n")
    assert min(free.cpu_millis, free.memory_mib, free.gpus) >= 0
    placed_ids = [f"w{i}" for i in range(20) if f"w{i}" not in s.pending]
    for wid in placed_ids:
        s.release(wid)
    assert s.free("n") == res(10000, 10000, 4)


def test_quota_is_enforced_per_tenant_and_freed_on_release() -> None:
    s = Scheduler([node("n", gpu=8)], quotas={"research": res(gpu=2)})
    assert s.submit(wl("a", gpu=2, tenant="research")).status is PLACED
    over = s.submit(wl("b", gpu=1, tenant="research"))
    assert (over.status, over.reason) == (REJECTED, "tenant 'research' quota exceeded")
    assert s.submit(wl("c", gpu=4, tenant="other")).status is PLACED  # no quota → unlimited
    s.release("a")
    assert s.submit(wl("d", gpu=1, tenant="research")).status is PLACED
    assert s.tenant_usage("research") == res(gpu=1)


def test_duplicate_ids_and_nodes() -> None:
    s = Scheduler([node("n")])
    s.submit(wl("w", cpu=1))
    assert s.submit(wl("w", cpu=1)).reason == "duplicate workload id"
    with pytest.raises(DuplicateNodeError):
        s.add_node(node("n"))


def test_release_unknown_and_pending() -> None:
    s = Scheduler([node("n", cpu=1000)])
    with pytest.raises(UnknownWorkloadError):
        s.release("ghost")
    s.submit(wl("a", cpu=1000))
    s.submit(wl("b", cpu=1000))
    s.release("b")  # cancelling pending work is allowed
    assert s.pending == []


def test_utilisation_reports_dominant_share() -> None:
    s = Scheduler([node("a", cpu=1000, mem=1000), node("b", cpu=1000, mem=1000)])
    s.submit(wl("w", cpu=250, mem=500))
    assert s.utilisation() == {"a": 0.5, "b": 0.0}
