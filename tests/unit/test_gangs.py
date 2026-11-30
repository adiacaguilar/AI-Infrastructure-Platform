import pytest
from pydantic import ValidationError

from ai_infra import Gang, PlacementStatus, Priority, Scheduler, UnknownWorkloadError
from tests.conftest import node, res, wl

PLACED, PENDING, REJECTED = (
    PlacementStatus.PLACED,
    PlacementStatus.PENDING,
    PlacementStatus.REJECTED,
)


def gang(id_: str = "g", replicas: int = 4, gpu: int = 2, **kw: object) -> Gang:
    return Gang.model_validate(
        {"id": id_, "tenant": "t", "replicas": replicas, "request": {"gpus": gpu}} | kw
    )


def gpu_cluster(n: int = 4, gpus: int = 2) -> list:  # type: ignore[type-arg]
    return [node(f"g{i}", gpu=gpus) for i in range(n)]


def test_all_replicas_placed_one_per_node_with_spread() -> None:
    s = Scheduler(gpu_cluster())
    p = s.submit_gang(gang())
    assert p.status is PLACED
    assert sorted(p.nodes.values()) == ["g0", "g1", "g2", "g3"]
    assert sorted(p.nodes) == ["g-0", "g-1", "g-2", "g-3"]


def test_all_or_nothing_never_places_a_partial_gang() -> None:
    s = Scheduler(gpu_cluster())
    s.submit(wl("blocker", gpu=2))  # one node fully used
    p = s.submit_gang(gang())  # needs 4 free nodes, only 3 available
    assert p.status is PENDING
    assert all(s.free(n).gpus == 2 for n in ("g1", "g2", "g3"))  # nothing partially reserved
    assert s.pending_gangs == ["g"]


def test_without_spread_replicas_share_nodes_best_fit() -> None:
    s = Scheduler([node("big", gpu=8), node("small", gpu=2)])
    p = s.submit_gang(gang(replicas=4, spread=False))
    placed = list(p.nodes.values())
    assert (placed.count("small"), placed.count("big")) == (1, 3)  # tight node filled first
    assert s.submit_gang(gang("h", replicas=2, spread=True)).status is PENDING


def test_infeasible_gang_is_rejected_immediately() -> None:
    s = Scheduler(gpu_cluster(n=3))
    p = s.submit_gang(gang(replicas=4))  # spread needs 4 nodes; only 3 exist
    assert (p.status, p.reason) == (REJECTED, "gang cannot fit even on an empty cluster")
    assert s.pending_gangs == []


def test_quota_applies_to_the_whole_gang() -> None:
    s = Scheduler(gpu_cluster(), quotas={"t": res(gpu=6)})
    p = s.submit_gang(gang(replicas=4, gpu=2))  # 8 GPUs > quota 6
    assert (p.status, p.reason) == (REJECTED, "tenant 't' quota exceeded")


def test_pending_gang_is_drained_as_a_unit_when_capacity_frees() -> None:
    s = Scheduler(gpu_cluster())
    s.submit(wl("blocker", gpu=2))
    s.submit_gang(gang())
    s.release("blocker")
    drained = s.drain_pending()
    assert sorted(d.workload_id for d in drained) == ["g-0", "g-1", "g-2", "g-3"]
    assert s.pending_gangs == []


def test_drain_interleaves_gangs_and_singles_by_priority_then_fifo() -> None:
    s = Scheduler(gpu_cluster(n=2))
    s.submit(wl("blocker-a", gpu=2))
    s.submit(wl("blocker-b", gpu=2))
    s.submit(wl("single-low", gpu=2, priority=Priority.LOW))
    s.submit_gang(gang(replicas=2, priority=Priority.HIGH))
    s.release("blocker-a")
    s.release("blocker-b")
    drained = [d.workload_id for d in s.drain_pending()]
    assert sorted(drained) == ["g-0", "g-1"]  # high-priority gang first; single still waits
    assert s.pending == ["single-low"]


def test_release_gang_and_errors() -> None:
    s = Scheduler(gpu_cluster())
    s.submit_gang(gang())
    assert s.submit_gang(gang()).reason == "duplicate gang id"
    s.release_gang("g")
    assert all(s.free(f"g{i}").gpus == 2 for i in range(4))
    with pytest.raises(UnknownWorkloadError):
        s.release_gang("g")
    s.submit(wl("blocker", gpu=2))
    s.submit_gang(gang("h"))
    s.release_gang("h")  # cancelling a pending gang
    assert s.pending_gangs == []


def test_member_id_collision_rejected() -> None:
    s = Scheduler(gpu_cluster())
    s.submit(wl("g-0", gpu=1))
    assert s.submit_gang(gang()).reason == "member id collides with an existing workload"


def test_gang_validation_and_total() -> None:
    with pytest.raises(ValidationError):
        gang(replicas=1)
    with pytest.raises(ValidationError, match="at least one resource"):
        Gang.model_validate({"id": "g", "tenant": "t", "replicas": 2, "request": {}})
    with pytest.raises(ValidationError, match="without requesting GPUs"):
        gang(gpu=0, request={"cpu_millis": 1}, gpu_model="a100")
    assert gang(replicas=3, gpu=2).total == res(gpu=6)


def test_gangs_respect_constraints_and_stay_queued_until_whole() -> None:
    s = Scheduler(
        [
            node("a100-0", gpu=2, gpu_model="a100"),
            node("a100-1", gpu=2, gpu_model="a100"),
            node("cordoned", gpu=2, gpu_model="a100", schedulable=False),
            node("l4", gpu=2, gpu_model="l4"),
        ]
    )
    p = s.submit_gang(gang(replicas=2, gpu_model="a100"))
    assert sorted(p.nodes.values()) == ["a100-0", "a100-1"]
    s.release_gang("g")
    s.submit(wl("one", gpu=2, gpu_model="a100"))
    s.submit_gang(gang("h", replicas=2, gpu_model="a100"))
    assert s.drain_pending() == []  # still only one a100 node free: gang stays whole and queued
    assert s.pending_gangs == ["h"]
