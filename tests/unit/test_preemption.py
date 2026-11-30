from ai_infra import PlacementStatus, Priority, Scheduler
from tests.conftest import node, res, wl

LOW, NORMAL, HIGH = Priority.LOW, Priority.NORMAL, Priority.HIGH


def test_preemption_is_off_by_default() -> None:
    s = Scheduler([node("n", cpu=4000)])
    s.submit(wl("low", cpu=4000, priority=LOW))
    assert s.submit(wl("vip", cpu=4000, priority=HIGH)).status is PlacementStatus.PENDING


def test_high_priority_evicts_lower_priority_and_victim_is_requeued() -> None:
    s = Scheduler([node("n", cpu=4000)], preemption=True)
    s.submit(wl("low", cpu=4000, priority=LOW))
    p = s.submit(wl("vip", cpu=4000, priority=HIGH))
    assert (p.status, p.node, p.preempted) == (PlacementStatus.PLACED, "n", ("low",))
    assert s.pending == ["low"]
    s.release("vip")
    assert [d.workload_id for d in s.drain_pending()] == ["low"]


def test_equal_or_higher_priority_work_is_never_evicted() -> None:
    s = Scheduler([node("n", cpu=4000)], preemption=True)
    s.submit(wl("a", cpu=4000, priority=NORMAL))
    assert s.submit(wl("b", cpu=1000, priority=NORMAL)).status is PlacementStatus.PENDING
    assert s.pending == ["b"]


def test_evicts_only_as_much_as_needed_lowest_priority_first() -> None:
    s = Scheduler([node("n", cpu=6000)], preemption=True)
    s.submit(wl("low-big", cpu=3000, priority=LOW))
    s.submit(wl("normal", cpu=2000, priority=NORMAL))
    s.submit(wl("low-small", cpu=1000, priority=LOW))
    p = s.submit(wl("vip", cpu=3000, priority=HIGH))
    assert p.preempted == ("low-big",)  # one large LOW victim suffices
    assert sorted(s.placed_on("n")) == ["low-small", "normal", "vip"]


def test_prefers_node_whose_victims_have_lowest_priority_then_fewest() -> None:
    s = Scheduler([node("a", cpu=2000), node("b", cpu=2000), node("c", cpu=2000)], preemption=True)
    s.submit(wl("normal-a", cpu=2000, priority=NORMAL))  # best-fit lands on a
    s.submit(wl("low-b1", cpu=1000, priority=LOW))
    s.submit(wl("low-b2", cpu=1000, priority=LOW))
    s.submit(wl("low-c", cpu=2000, priority=LOW))
    assert s.node_of("low-b1") == s.node_of("low-b2") == "b"
    assert s.node_of("low-c") == "c"
    p = s.submit(wl("vip", cpu=2000, priority=HIGH))
    assert (p.node, p.preempted) == ("c", ("low-c",))  # LOW victims, and only one of them


def test_preemption_respects_constraints_and_capacity() -> None:
    s = Scheduler(
        [node("cpu", cpu=8000), node("gpu", cpu=8000, gpu=1, gpu_model="l4")], preemption=True
    )
    s.submit(wl("low", cpu=8000, priority=LOW))  # lands on cpu (GPU penalty)
    assert s.node_of("low") == "cpu"
    p = s.submit(wl("vip", gpu=1, gpu_model="l4", cpu=8000, priority=HIGH))
    assert (p.node, p.preempted) == ("gpu", ())  # fits without eviction


def test_quota_admission_still_applies_with_preemption() -> None:
    s = Scheduler([node("n", cpu=4000)], quotas={"t": res(cpu=1000)}, preemption=True)
    s.submit(wl("low", cpu=4000, priority=LOW, tenant="other"))
    p = s.submit(wl("vip", cpu=2000, priority=HIGH, tenant="t"))
    assert p.status is PlacementStatus.REJECTED
    assert s.placed_on("n") == ["low"]


def test_lookup_helpers() -> None:
    s = Scheduler([node("n", cpu=1000)])
    s.submit(wl("a", cpu=1000))
    s.submit(wl("b", cpu=1000))
    assert (s.node_of("a"), s.node_of("b")) == ("n", None)
    assert s.workload("b").id == "b"


def test_preemption_skips_nodes_that_cannot_host_the_workload() -> None:
    s = Scheduler(
        [
            node("cordoned", cpu=8000, schedulable=False),
            node("tiny", cpu=1000),
            node("n", cpu=4000),
        ],
        preemption=True,
    )
    s.submit(wl("low-tiny", cpu=1000, priority=LOW))
    s.submit(wl("low-n", cpu=4000, priority=LOW))
    p = s.submit(wl("vip", cpu=4000, priority=HIGH))
    assert (p.node, p.preempted) == ("n", ("low-n",))
