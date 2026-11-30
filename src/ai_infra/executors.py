"""Executors turn placement decisions into running work.

The scheduler decides *where*; an executor makes it *happen*. Executors are deliberately
dumb: they start, stop and report status, and never make placement decisions.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from enum import StrEnum
from types import TracebackType
from typing import Protocol

from ai_infra.errors import InfraError
from ai_infra.model import Workload


class ExecutionError(InfraError):
    """An executor could not start or stop a workload."""


class ExecState(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    STOPPED = "stopped"
    UNKNOWN = "unknown"


class Executor(Protocol):
    def start(self, workload: Workload, node: str) -> None:
        """Begin running ``workload`` on ``node``. Raises ExecutionError on failure."""

    def stop(self, workload_id: str) -> None:
        """Stop a workload if running. Idempotent."""

    def status(self, workload_id: str) -> ExecState:
        """Current state; UNKNOWN for ids this executor never started."""

    def close(self) -> None:
        """Stop everything this executor started. Called on control-plane shutdown."""


@dataclass
class DryRunExecutor:
    """Records intended actions without running anything (plans, tests, CI)."""

    log: list[tuple[str, str, str]] = field(default_factory=list)
    _state: dict[str, ExecState] = field(default_factory=dict)

    def start(self, workload: Workload, node: str) -> None:
        self.log.append(("start", workload.id, node))
        self._state[workload.id] = ExecState.RUNNING

    def stop(self, workload_id: str) -> None:
        if self._state.get(workload_id) is ExecState.RUNNING:
            self.log.append(("stop", workload_id, ""))
            self._state[workload_id] = ExecState.STOPPED

    def status(self, workload_id: str) -> ExecState:
        return self._state.get(workload_id, ExecState.UNKNOWN)

    def close(self) -> None:
        for workload_id, state in list(self._state.items()):
            if state is ExecState.RUNNING:
                self.stop(workload_id)

    def finish(self, workload_id: str, *, ok: bool = True) -> None:
        """Test helper: simulate the workload exiting on its own."""
        self._state[workload_id] = ExecState.SUCCEEDED if ok else ExecState.FAILED


class LocalProcessExecutor:
    """Runs ``workload.command`` as a local subprocess (single-machine development).

    Security: argv is executed directly, never via a shell. The child gets a minimal
    environment (``PATH`` plus ``AI_INFRA_WORKLOAD_ID`` / ``AI_INFRA_NODE``) so host secrets in
    the parent environment are not inherited. Resource requests are *not* enforced here;
    that is the job of a container or Kubernetes executor (roadmap).
    """

    def __init__(self, grace_s: float = 5.0) -> None:
        self._grace = grace_s
        self._procs: dict[str, subprocess.Popen[bytes]] = {}
        self._stopped: set[str] = set()

    def start(self, workload: Workload, node: str) -> None:
        if not workload.command:
            raise ExecutionError(f"workload {workload.id!r} has no command")
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "AI_INFRA_WORKLOAD_ID": workload.id,
            "AI_INFRA_NODE": node,
        }
        try:
            self._procs[workload.id] = subprocess.Popen(  # noqa: S603 - argv list, no shell
                list(workload.command),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise ExecutionError(f"cannot start {workload.id!r}: {exc}") from exc

    def stop(self, workload_id: str) -> None:
        proc = self._procs.get(workload_id)
        if proc is None or proc.poll() is not None:
            return
        self._stopped.add(workload_id)
        proc.terminate()
        try:
            proc.wait(self._grace)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def close(self) -> None:
        """Stop every running child and reap all children (no zombies, no leaked handles)."""
        for workload_id, proc in self._procs.items():
            if proc.poll() is None:
                self.stop(workload_id)
            proc.wait()

    def __enter__(self) -> LocalProcessExecutor:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def status(self, workload_id: str) -> ExecState:
        proc = self._procs.get(workload_id)
        if proc is None:
            return ExecState.UNKNOWN
        code = proc.poll()
        if code is None:
            return ExecState.RUNNING
        if workload_id in self._stopped:
            return ExecState.STOPPED
        return ExecState.SUCCEEDED if code == 0 else ExecState.FAILED
