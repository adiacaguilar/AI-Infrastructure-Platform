"""Admission control and placement.

Decision procedure for a workload ``w`` (all steps deterministic):

1. **Admission** — reject if ``w`` would push its tenant over quota, or if no node in the
   cluster could *ever* host it (capacity, GPU model, selector). Rejections are final.
2. **Filter** — keep schedulable nodes that match GPU model and selector and have enough
   *free* capacity right now.
3. **Score** — best-fit: prefer the node with the least capacity left over after placement,
   measured as the sum of per-dimension free fractions (packs tightly and keeps large holes
   for large jobs). GPU-less workloads get a penalty on GPU nodes so scarce accelerators are
   not consumed by CPU work. A max-based score is deliberately *not* used: one untouched
   dimension would mask differences in the others.
4. **Tie-break** — node name, so identical inputs always produce identical placements.

If nothing passes the filter the workload is ``PENDING``; :meth:`Scheduler.drain_pending`
retries pending work in priority order after capacity is released.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from ai_infra.errors import DuplicateNodeError, UnknownWorkloadError
from ai_infra.model import Node, Placement, PlacementStatus, Workload
from ai_infra.resources import Resources

logger = logging.getLogger(__name__)

GPU_HOARDING_PENALTY = 1.0


@dataclass(slots=True)
class _NodeState:
    node: Node
    allocated: Resources = field(default_factory=Resources.zero)

    @property
    def free(self) -> Resources:
        return self.node.capacity - self.allocated


def _matches(node: Node, w: Workload) -> bool:
    if w.gpu_model is not None and node.gpu_model != w.gpu_model:
        return False
    return all(node.labels.get(k) == v for k, v in w.node_selector.items())


class Scheduler:
    def __init__(
        self, nodes: Iterable[Node] = (), quotas: Mapping[str, Resources] | None = None
    ) -> None:
        self._nodes: dict[str, _NodeState] = {}
        self._quotas = dict(quotas or {})
        self._placed: dict[str, tuple[Workload, str]] = {}
        self._pending: dict[str, Workload] = {}
        for n in nodes:
            self.add_node(n)

    # ---- cluster membership -------------------------------------------------
    def add_node(self, node: Node) -> None:
        if node.name in self._nodes:
            raise DuplicateNodeError(f"node {node.name!r} already registered")
        self._nodes[node.name] = _NodeState(node)

    # ---- queries ------------------------------------------------------------
    def free(self, node_name: str) -> Resources:
        return self._nodes[node_name].free

    def tenant_usage(self, tenant: str) -> Resources:
        total = Resources.zero()
        for w, _ in self._placed.values():
            if w.tenant == tenant:
                total += w.request
        return total

    @property
    def pending(self) -> list[str]:
        return list(self._pending)

    def utilisation(self) -> dict[str, float]:
        """Dominant-share utilisation per node, 0.0-1.0."""
        return {
            name: s.allocated.dominant_share(s.node.capacity)
            for name, s in sorted(self._nodes.items())
        }

    # ---- decisions ----------------------------------------------------------
    def submit(self, w: Workload) -> Placement:
        if w.id in self._placed or w.id in self._pending:
            return Placement(
                workload_id=w.id, status=PlacementStatus.REJECTED, reason="duplicate workload id"
            )
        reason = self._admission_error(w)
        if reason is not None:
            logger.info("rejected", extra={"workload": w.id, "reason": reason})
            return Placement(workload_id=w.id, status=PlacementStatus.REJECTED, reason=reason)
        placement = self._try_place(w)
        if placement.status is PlacementStatus.PENDING:
            self._pending[w.id] = w
        return placement

    def release(self, workload_id: str) -> None:
        if workload_id in self._pending:
            del self._pending[workload_id]
            return
        try:
            w, node_name = self._placed.pop(workload_id)
        except KeyError:
            raise UnknownWorkloadError(workload_id) from None
        state = self._nodes[node_name]
        state.allocated = state.allocated - w.request

    def drain_pending(self) -> list[Placement]:
        """Retry pending workloads, highest priority first, then submission order."""
        order = sorted(
            enumerate(self._pending.values()), key=lambda iw: (-iw[1].priority.rank, iw[0])
        )
        placed: list[Placement] = []
        for _, w in order:
            p = self._try_place(w)
            if p.status is PlacementStatus.PLACED:
                del self._pending[w.id]
                placed.append(p)
        return placed

    # ---- internals ----------------------------------------------------------
    def _admission_error(self, w: Workload) -> str | None:
        quota = self._quotas.get(w.tenant)
        if quota is not None and not (self.tenant_usage(w.tenant) + w.request).fits_within(quota):
            return f"tenant {w.tenant!r} quota exceeded"
        could_ever_fit = any(
            s.node.schedulable and _matches(s.node, w) and w.request.fits_within(s.node.capacity)
            for s in self._nodes.values()
        )
        if not could_ever_fit:
            return "no node can satisfy this request"
        return None

    def _try_place(self, w: Workload) -> Placement:
        candidates: list[tuple[float, str]] = []
        for name, s in self._nodes.items():
            if not (s.node.schedulable and _matches(s.node, w) and w.request.fits_within(s.free)):
                continue
            remaining = (s.free - w.request).total_share(s.node.capacity)
            penalty = GPU_HOARDING_PENALTY if (w.request.gpus == 0 and s.node.capacity.gpus) else 0
            candidates.append((remaining + penalty, name))
        if not candidates:
            return Placement(
                workload_id=w.id,
                status=PlacementStatus.PENDING,
                reason="insufficient free capacity",
            )
        _, best = min(candidates)
        state = self._nodes[best]
        state.allocated = state.allocated + w.request
        self._placed[w.id] = (w, best)
        logger.info("placed", extra={"workload": w.id, "node": best})
        return Placement(workload_id=w.id, status=PlacementStatus.PLACED, node=best)
