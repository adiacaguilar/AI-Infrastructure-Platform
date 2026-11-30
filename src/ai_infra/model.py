"""Domain model: nodes, workloads, and placement decisions."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_infra.resources import Resources

NAME = r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$"  # DNS-1123 label


class Node(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=NAME)
    capacity: Resources
    gpu_model: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    schedulable: bool = True

    @model_validator(mode="after")
    def _gpu_model_requires_gpus(self) -> Node:
        if self.gpu_model is not None and self.capacity.gpus == 0:
            raise ValueError("gpu_model set on a node without GPUs")
        return self


class Priority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"

    @property
    def rank(self) -> int:
        return {"low": 0, "normal": 1, "high": 2}[self.value]


class Workload(BaseModel):
    """A request to run something (training job, inference replica, eval batch)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=NAME)
    tenant: str = Field(pattern=NAME)
    request: Resources
    priority: Priority = Priority.NORMAL
    gpu_model: str | None = None
    node_selector: dict[str, str] = Field(default_factory=dict)
    command: tuple[str, ...] = Field(default=(), max_length=256)
    """argv for executors that run processes; never interpreted by a shell."""

    @model_validator(mode="after")
    def _non_empty_request(self) -> Workload:
        if self.request == Resources.zero():
            raise ValueError("workload must request at least one resource")
        if self.gpu_model is not None and self.request.gpus == 0:
            raise ValueError("gpu_model requested without requesting GPUs")
        return self


class PlacementStatus(StrEnum):
    PLACED = "placed"
    PENDING = "pending"  # valid, but no capacity right now
    REJECTED = "rejected"  # can never be satisfied as specified (or violates quota)


class Placement(BaseModel):
    model_config = ConfigDict(frozen=True)

    workload_id: str
    status: PlacementStatus
    node: str | None = None
    reason: str | None = None
    preempted: tuple[str, ...] = ()


class Gang(BaseModel):
    """N identical replicas that must all be placed together, or not at all.

    Typical for distributed training: a partially placed job holds accelerators while it
    waits for the rest, which wastes capacity and can deadlock the cluster.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=NAME)
    tenant: str = Field(pattern=NAME)
    replicas: int = Field(ge=2, le=256)
    request: Resources
    priority: Priority = Priority.NORMAL
    gpu_model: str | None = None
    node_selector: dict[str, str] = Field(default_factory=dict)
    spread: bool = True
    """Place at most one replica per node (anti-affinity)."""

    @model_validator(mode="after")
    def _valid_members(self) -> Gang:
        if self.request == Resources.zero():
            raise ValueError("gang replicas must request at least one resource")
        if self.gpu_model is not None and self.request.gpus == 0:
            raise ValueError("gpu_model requested without requesting GPUs")
        return self

    def members(self) -> list[Workload]:
        return [
            Workload(
                id=f"{self.id}-{i}",
                tenant=self.tenant,
                request=self.request,
                priority=self.priority,
                gpu_model=self.gpu_model,
                node_selector=self.node_selector,
            )
            for i in range(self.replicas)
        ]

    @property
    def total(self) -> Resources:
        total = Resources.zero()
        for _ in range(self.replicas):
            total += self.request
        return total


class GangPlacement(BaseModel):
    model_config = ConfigDict(frozen=True)

    gang_id: str
    status: PlacementStatus
    nodes: dict[str, str] = Field(default_factory=dict)  # member id -> node
    reason: str | None = None
