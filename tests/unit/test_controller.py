import pytest

from ai_infra import (
    Controller,
    DryRunExecutor,
    ExecState,
    ExecutionError,
    PlacementStatus,
    Priority,
    Scheduler,
    UnknownWorkloadError,
    Workload,
)
from tests.conftest import node, wl


def make(*, preemption: bool = False) -> tuple[Controller, DryRunExecutor]:
    ex = DryRunExecutor()
    return Controller(Scheduler([node("n", cpu=4000)], preemption=preemption), ex), ex


def test_placed_work_is_started_and_pending_work_is_not() -> None:
    c, ex = make()
    c.submit(wl("a", cpu=4000))
    assert c.submit(wl("b", cpu=1000)).status is PlacementStatus.PENDING
    assert ex.log == [("start", "a", "n")]
    assert ex.status("b") is ExecState.UNKNOWN


def test_preempted_victims_are_stopped() -> None:
    c, ex = make(preemption=True)
    c.submit(wl("low", cpu=4000, priority=Priority.LOW))
    c.submit(wl("vip", cpu=4000, priority=Priority.HIGH))
    assert ex.log == [("start", "low", "n"), ("stop", "low", ""), ("start", "vip", "n")]
    assert [e.kind for e in c.events] == ["started", "preempted", "started"]


def test_cancel_stops_releases_and_starts_queued_work() -> None:
    c, ex = make()
    c.submit(wl("a", cpu=4000))
    c.submit(wl("b", cpu=4000))
    c.cancel("a")
    assert ex.log[-2:] == [("stop", "a", ""), ("start", "b", "n")]
    assert c.scheduler.node_of("b") == "n"
    with pytest.raises(UnknownWorkloadError):
        c.cancel("ghost")


def test_reconcile_releases_finished_work_and_drains() -> None:
    c, ex = make()
    c.submit(wl("a", cpu=4000))
    c.submit(wl("b", cpu=4000))
    assert c.reconcile() == []
    ex.finish("a", ok=False)
    assert c.reconcile() == ["a"]
    assert c.events[-2].detail == "failed"
    assert ex.log[-1] == ("start", "b", "n")


class FailingExecutor(DryRunExecutor):
    def start(self, workload: Workload, node: str) -> None:
        raise ExecutionError("image pull failed")


def test_start_failure_rejects_and_frees_capacity() -> None:
    c = Controller(Scheduler([node("n", cpu=4000)]), FailingExecutor())
    p = c.submit(wl("a", cpu=4000))
    assert (p.status, p.reason) == (PlacementStatus.REJECTED, "executor failed to start workload")
    assert c.scheduler.free("n").cpu_millis == 4000
    assert c.events[-1].kind == "start_failed"


def test_dry_run_stop_is_idempotent() -> None:
    ex = DryRunExecutor()
    ex.stop("never-started")
    assert ex.log == []


def test_close_stops_only_running_work() -> None:
    c, ex = make()
    c.submit(wl("a", cpu=2000))
    c.submit(wl("b", cpu=2000))
    ex.finish("a")
    c.close()
    assert (ex.status("a"), ex.status("b")) == (ExecState.SUCCEEDED, ExecState.STOPPED)
