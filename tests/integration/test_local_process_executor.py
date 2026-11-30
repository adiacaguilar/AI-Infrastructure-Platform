"""LocalProcessExecutor with real subprocesses, alone and under the Controller."""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator

import pytest

from ai_infra import (
    Controller,
    ExecState,
    ExecutionError,
    LocalProcessExecutor,
    Resources,
    Scheduler,
    Workload,
)
from tests.conftest import node

PY = sys.executable


def job(id_: str, *code: str) -> Workload:
    return Workload(
        id=id_, tenant="t", request=Resources(cpu_millis=1000), command=(PY, "-c", ";".join(code))
    )


def wait_until(predicate, timeout: float = 10.0) -> None:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met in time")
        time.sleep(0.02)


@pytest.fixture
def ex() -> Iterator[LocalProcessExecutor]:
    with LocalProcessExecutor(grace_s=2) as executor:
        yield executor


def test_exit_codes_map_to_states(ex: LocalProcessExecutor) -> None:
    ex.start(job("ok", "import sys", "sys.exit(0)"), "n")
    ex.start(job("bad", "import sys", "sys.exit(3)"), "n")
    wait_until(lambda: ex.status("ok") is not ExecState.RUNNING)
    wait_until(lambda: ex.status("bad") is not ExecState.RUNNING)
    assert (ex.status("ok"), ex.status("bad")) == (ExecState.SUCCEEDED, ExecState.FAILED)
    assert ex.status("never") is ExecState.UNKNOWN


def test_stop_terminates_and_is_idempotent(ex: LocalProcessExecutor) -> None:
    ex.start(job("sleeper", "import time", "time.sleep(30)"), "n")
    assert ex.status("sleeper") is ExecState.RUNNING
    ex.stop("sleeper")
    assert ex.status("sleeper") is ExecState.STOPPED
    ex.stop("sleeper")
    ex.stop("unknown")


def test_kill_after_grace_period_when_sigterm_is_ignored() -> None:
    with LocalProcessExecutor(grace_s=0.2) as ex:
        _stubborn(ex)


def _stubborn(ex: LocalProcessExecutor) -> None:
    ex.start(
        job(
            "stubborn",
            "import signal, time",
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)",
            "print('ready', flush=True)",
            "time.sleep(30)",
        ),
        "n",
    )
    time.sleep(0.3)  # let the child install its SIGTERM handler
    started = time.monotonic()
    ex.stop("stubborn")
    assert ex.status("stubborn") is ExecState.STOPPED
    assert time.monotonic() - started < 5


def test_child_gets_minimal_environment(
    monkeypatch: pytest.MonkeyPatch, ex: LocalProcessExecutor
) -> None:
    monkeypatch.setenv("HOST_SECRET_TOKEN", "do-not-leak")
    ex.start(
        job(
            "env",
            "import os, sys",
            "ok = 'HOST_SECRET_TOKEN' not in os.environ",
            "ok = ok and os.environ['AI_INFRA_NODE'] == 'node-7'",
            "ok = ok and os.environ['AI_INFRA_WORKLOAD_ID'] == 'env'",
            "sys.exit(0 if ok else 9)",
        ),
        "node-7",
    )
    wait_until(lambda: ex.status("env") is not ExecState.RUNNING)
    assert ex.status("env") is ExecState.SUCCEEDED


def test_start_errors(ex: LocalProcessExecutor) -> None:
    with pytest.raises(ExecutionError, match="no command"):
        ex.start(Workload(id="w", tenant="t", request=Resources(cpu_millis=1)), "n")
    with pytest.raises(ExecutionError, match="cannot start"):
        ex.start(
            Workload(
                id="x",
                tenant="t",
                request=Resources(cpu_millis=1),
                command=("/nonexistent/binary",),
            ),
            "n",
        )


def test_controller_reconciles_real_processes(ex: LocalProcessExecutor) -> None:
    c = Controller(Scheduler([node("n", cpu=1000)]), ex)
    c.submit(job("first", "pass"))
    c.submit(job("second", "pass"))
    assert c.scheduler.pending == ["second"]
    wait_until(lambda: ex.status("first") is ExecState.SUCCEEDED)
    assert c.reconcile() == ["first"]
    assert c.scheduler.node_of("second") == "n"


def test_close_stops_running_children_and_reaps_finished_ones() -> None:
    ex = LocalProcessExecutor(grace_s=2)
    ex.start(job("long", "import time", "time.sleep(30)"), "n")
    ex.start(job("short", "pass"), "n")
    wait_until(lambda: ex.status("short") is ExecState.SUCCEEDED)  # finished before close()
    ex.close()
    assert ex.status("long") is ExecState.STOPPED
    assert ex.status("short") is ExecState.SUCCEEDED
