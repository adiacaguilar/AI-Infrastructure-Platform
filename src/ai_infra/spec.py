"""Declarative cluster plan: the file format accepted by ``ai-infra plan``."""

from __future__ import annotations

import pathlib

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_infra.model import Node, Placement, Workload
from ai_infra.resources import Resources
from ai_infra.scheduler import Scheduler

MAX_SPEC_BYTES = 5 * 1024 * 1024
MAX_ITEMS = 10_000


class ClusterPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[Node] = Field(min_length=1, max_length=MAX_ITEMS)
    quotas: dict[str, Resources] = Field(default_factory=dict)
    workloads: list[Workload] = Field(default_factory=list, max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _unique_names(self) -> ClusterPlan:
        names = [n.name for n in self.nodes]
        if len(names) != len(set(names)):
            raise ValueError("node names must be unique")
        return self

    @classmethod
    def load(cls, path: pathlib.Path) -> ClusterPlan:
        size = path.stat().st_size
        if size > MAX_SPEC_BYTES:
            raise ValueError(f"spec file is {size} bytes; limit is {MAX_SPEC_BYTES}")
        return cls.model_validate_json(path.read_bytes())

    def run(self, *, preemption: bool = False) -> tuple[list[Placement], Scheduler]:
        """Submit every workload in file order and return the decisions."""
        scheduler = Scheduler(self.nodes, self.quotas, preemption=preemption)
        return [scheduler.submit(w) for w in self.workloads], scheduler
