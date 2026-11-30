import pytest
from pydantic import ValidationError

from ai_infra import Node, Priority, Workload
from tests.conftest import node, res, wl


@pytest.mark.parametrize("name", ["", "Upper", "-lead", "trail-", "a_b", "x" * 64])
def test_names_must_be_dns_labels(name: str) -> None:
    with pytest.raises(ValidationError):
        node(name)


def test_gpu_model_requires_gpu_capacity() -> None:
    with pytest.raises(ValidationError, match="without GPUs"):
        node("n", gpu_model="a100")
    assert node("n", gpu=1, gpu_model="a100").gpu_model == "a100"


def test_workload_must_request_something() -> None:
    with pytest.raises(ValidationError, match="at least one resource"):
        wl("w")


def test_workload_gpu_model_requires_gpus() -> None:
    with pytest.raises(ValidationError, match="without requesting GPUs"):
        wl("w", cpu=1, gpu_model="a100")


def test_priority_ordering() -> None:
    assert Priority.LOW.rank < Priority.NORMAL.rank < Priority.HIGH.rank


def test_models_are_frozen_and_strict() -> None:
    with pytest.raises(ValidationError):
        Node.model_validate({"name": "n", "capacity": {}, "zone": "a"})
    w = wl("w", cpu=1)
    with pytest.raises(ValidationError):
        w.tenant = "other"  # type: ignore[misc]
    assert Workload.model_validate_json(w.model_dump_json()) == w
    assert res(1) == res(1)
