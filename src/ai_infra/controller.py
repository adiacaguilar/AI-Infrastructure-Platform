"""Keeps the scheduler's view and the executor's reality consistent."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from ai_infra.executors import ExecState, ExecutionError, Executor
from ai_infra.model import Gang, GangPlacement, Placement, PlacementStatus, Workload
from ai_infra.scheduler import Scheduler

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ControllerEvent:
    kind: str  # started | stopped | preempted | completed | start_failed
    workload_id: str
    node: str | None = None
    detail: str | None = None


class Controller:
    """Thread-safe facade: every mutation goes through one lock.

    * ``submit``: schedule; start if placed; stop any preempted victims (they are re-queued).
    * ``cancel``: stop and release, then start anything the freed capacity allows.
    * ``reconcile``: release workloads whose process has exited, then drain the queue.
    A workload that fails to start is released so its capacity is not leaked.
    """

    def __init__(self, scheduler: Scheduler, executor: Executor) -> None:
        self.scheduler = scheduler
        self.executor = executor
        self.events: list[ControllerEvent] = []
        self._lock = threading.RLock()

    def submit(self, workload: Workload) -> Placement:
        with self._lock:
            placement = self.scheduler.submit(workload)
            for victim in placement.preempted:
                self.executor.stop(victim)
                self.events.append(ControllerEvent("preempted", victim, detail=workload.id))
            placed = placement.status is PlacementStatus.PLACED and placement.node is not None
            if placed and not self._start(workload, placement.node or ""):
                return placement.model_copy(
                    update={
                        "status": PlacementStatus.REJECTED,
                        "node": None,
                        "reason": "executor failed to start workload",
                    }
                )
            return placement

    def submit_gang(self, gang: Gang) -> GangPlacement:
        """Schedule a gang; start every member, or roll the whole gang back."""
        with self._lock:
            placement = self.scheduler.submit_gang(gang)
            if placement.status is not PlacementStatus.PLACED:
                return placement
            if not self._start_gang(gang, placement.nodes):
                return placement.model_copy(
                    update={
                        "status": PlacementStatus.REJECTED,
                        "nodes": {},
                        "reason": "executor failed to start every gang member",
                    }
                )
            return placement

    def cancel_gang(self, gang_id: str) -> None:
        with self._lock:
            for member in self.scheduler.gang_members(gang_id):
                self.executor.stop(member)
            self.scheduler.release_gang(gang_id)
            self.events.append(ControllerEvent("stopped", gang_id))
            self._drain()

    def _start_gang(self, gang: Gang, nodes: dict[str, str]) -> bool:
        started: list[str] = []
        for member in gang.members():
            try:
                self.executor.start(member, nodes[member.id])
            except ExecutionError as exc:
                for wid in started:  # all-or-nothing extends to execution
                    self.executor.stop(wid)
                self.scheduler.release_gang(gang.id)
                self.events.append(ControllerEvent("start_failed", gang.id, detail=str(exc)))
                return False
            started.append(member.id)
            self.events.append(ControllerEvent("started", member.id, nodes[member.id]))
        return True

    def cancel(self, workload_id: str) -> None:
        with self._lock:
            self.executor.stop(workload_id)
            self.scheduler.release(workload_id)
            self.events.append(ControllerEvent("stopped", workload_id))
            self._drain()

    def reconcile(self) -> list[str]:
        """Release workloads that finished on their own; return their ids."""
        with self._lock:
            done = []
            for node in self.scheduler.utilisation():
                for wid in self.scheduler.placed_on(node):
                    state = self.executor.status(wid)
                    if state in (ExecState.SUCCEEDED, ExecState.FAILED):
                        self.scheduler.release(wid)
                        self.events.append(ControllerEvent("completed", wid, node, state.value))
                        done.append(wid)
            if done:
                self._drain()
            return done

    def close(self) -> None:
        """Stop all running work (executor-side). Scheduler state is left as-is."""
        with self._lock:
            self.executor.close()

    def _start(self, workload: Workload, node: str) -> bool:
        try:
            self.executor.start(workload, node)
        except ExecutionError as exc:
            self.scheduler.release(workload.id)
            self.events.append(ControllerEvent("start_failed", workload.id, node, str(exc)))
            logger.warning("start failed", extra={"workload": workload.id, "node": node})
            return False
        self.events.append(ControllerEvent("started", workload.id, node))
        return True

    def _drain(self) -> None:
        for p in self.scheduler.drain_pending():  # drained placements always carry a node
            self._start(self.scheduler.workload(p.workload_id), str(p.node))
