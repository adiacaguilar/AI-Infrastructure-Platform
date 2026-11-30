"""Resource vectors with exact integer arithmetic.

CPU is expressed in millicores and memory in MiB so that capacity accounting never
accumulates floating-point error — a scheduler that over-commits by 0.0000001 cores
because of rounding is a scheduler that eventually over-commits by a whole node.
"""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field


class Resources(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    cpu_millis: int = Field(default=0, ge=0)
    memory_mib: int = Field(default=0, ge=0)
    gpus: int = Field(default=0, ge=0)

    @classmethod
    def zero(cls) -> Self:
        return cls()

    def __add__(self, other: Resources) -> Resources:
        return Resources(
            cpu_millis=self.cpu_millis + other.cpu_millis,
            memory_mib=self.memory_mib + other.memory_mib,
            gpus=self.gpus + other.gpus,
        )

    def __sub__(self, other: Resources) -> Resources:
        """Subtract; raises ValueError (via validation) if any dimension would go negative."""
        return Resources(
            cpu_millis=self.cpu_millis - other.cpu_millis,
            memory_mib=self.memory_mib - other.memory_mib,
            gpus=self.gpus - other.gpus,
        )

    def fits_within(self, capacity: Resources) -> bool:
        return (
            self.cpu_millis <= capacity.cpu_millis
            and self.memory_mib <= capacity.memory_mib
            and self.gpus <= capacity.gpus
        )

    def _shares(self, capacity: Resources) -> list[float]:
        return [
            used / total
            for used, total in (
                (self.cpu_millis, capacity.cpu_millis),
                (self.memory_mib, capacity.memory_mib),
                (self.gpus, capacity.gpus),
            )
            if total > 0
        ]

    def total_share(self, capacity: Resources) -> float:
        """Sum of per-dimension fractions of ``capacity`` (used as the best-fit score)."""
        return sum(self._shares(capacity))

    def dominant_share(self, capacity: Resources) -> float:
        """Largest fraction of ``capacity`` this vector consumes across dimensions (DRF)."""
        return max(self._shares(capacity), default=0.0)
