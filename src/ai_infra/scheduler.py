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
from ai_infra.model import Gang, GangPlacement, Node, Placement, PlacementStatus, Workload
from ai_infra.resources import Resources

logger = logging.getLogger(__name__)

GPU_HOARDING_PENALTY = 1.0


@dataclass(slots=True)
class _NodeState:
    node: Node
    allocated: Resources = field(default_factory=Resources.zero)
    free: Resources = field(init=False)
    """Cached ``capacity - allocated``; updated on every place/release."""

    def __post_init__(self) -> None:
        self.free = self.node.capacity

    def add(self, r: Resources) -> None:
        self.allocated = self.allocated + r
        self.free = self.free - r

    def remove(self, r: Resources) -> None:
        self.allocated = self.allocated - r
        self.free = self.free + r


def _fits(r: Resources, free: Resources) -> bool:
    return (
        r.cpu_millis <= free.cpu_millis and r.memory_mib <= free.memory_mib and r.gpus <= free.gpus
    )


def _leftover_share(free: Resources, r: Resources, cap: Resources) -> float:
    """``(free - r).total_share(cap)`` without allocating an intermediate model.

    The hot loop of every decision evaluates this once per node; building a validated
    Resources per node made a decision cost ~5 ms on a 1,500-node cluster. The arithmetic
    and summation order match :meth:`Resources.total_share` exactly, so placements are
    bit-for-bit identical.
    """
    total = 0.0
    if cap.cpu_millis:
        total += (free.cpu_millis - r.cpu_millis) / cap.cpu_millis
    if cap.memory_mib:
        total += (free.memory_mib - r.memory_mib) / cap.memory_mib
    if cap.gpus:
        total += (free.gpus - r.gpus) / cap.gpus
    return total


def _matches(node: Node, w: Workload) -> bool:
    if w.gpu_model is not None and node.gpu_model != w.gpu_model:
        return False
    if not w.node_selector:
        return True
    return all(node.labels.get(k) == v for k, v in w.node_selector.items())


class Scheduler:
    def __init__(
        self,
        nodes: Iterable[Node] = (),
        quotas: Mapping[str, Resources] | None = None,
        *,
        preemption: bool = False,
    ) -> None:
        self.preemption = preemption
        self._nodes: dict[str, _NodeState] = {}
        self._quotas = dict(quotas or {})
        self._placed: dict[str, tuple[Workload, str]] = {}
        self._pending: dict[str, Workload] = {}
        self._gangs: dict[str, Gang] = {}  # placed gangs
        self._pending_gangs: dict[str, Gang] = {}
        self._seq: dict[str, int] = {}  # submission order for FIFO across singles and gangs
        self._counter = 0
        self._usage: dict[str, Resources] = {}  # tenant -> sum of placed requests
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
        return self._usage.get(tenant, Resources.zero())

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
        if placement.status is PlacementStatus.PENDING and self.preemption:
            placement = self._try_preempt(w) or placement
        if placement.status is PlacementStatus.PENDING:
            self._pending[w.id] = w
            self._seq.setdefault(w.id, self._next_seq())
        return placement

    def _next_seq(self) -> int:
        self._counter += 1
        return self._counter

    # ---- gangs --------------------------------------------------------------
    def submit_gang(self, gang: Gang) -> GangPlacement:
        """Place every replica of ``gang`` or none of them."""
        if gang.id in self._gangs or gang.id in self._pending_gangs:
            return GangPlacement(
                gang_id=gang.id, status=PlacementStatus.REJECTED, reason="duplicate gang id"
            )
        members = gang.members()
        if any(m.id in self._placed or m.id in self._pending for m in members):
            return GangPlacement(
                gang_id=gang.id,
                status=PlacementStatus.REJECTED,
                reason="member id collides with an existing workload",
            )
        quota = self._quotas.get(gang.tenant)
        if quota is not None and not (self.tenant_usage(gang.tenant) + gang.total).fits_within(
            quota
        ):
            return GangPlacement(
                gang_id=gang.id,
                status=PlacementStatus.REJECTED,
                reason=f"tenant {gang.tenant!r} quota exceeded",
            )
        empty = {n: s.node.capacity for n, s in self._nodes.items()}
        if self._plan_gang(members, empty, spread=gang.spread) is None:
            return GangPlacement(
                gang_id=gang.id,
                status=PlacementStatus.REJECTED,
                reason="gang cannot fit even on an empty cluster",
            )
        placement = self._try_place_gang(gang, members)
        if placement.status is PlacementStatus.PENDING:
            self._pending_gangs[gang.id] = gang
            self._seq.setdefault(gang.id, self._next_seq())
        return placement

    def release_gang(self, gang_id: str) -> None:
        if gang_id in self._pending_gangs:
            del self._pending_gangs[gang_id]
            return
        try:
            gang = self._gangs.pop(gang_id)
        except KeyError:
            raise UnknownWorkloadError(gang_id) from None
        for m in gang.members():
            self.release(m.id)

    def gang_tenant(self, gang_id: str) -> str | None:
        gang = self._gangs.get(gang_id) or self._pending_gangs.get(gang_id)
        return gang.tenant if gang else None

    def gang_members(self, gang_id: str) -> list[str]:
        gang = self._gangs.get(gang_id)
        return [m.id for m in gang.members()] if gang else []

    @property
    def pending_gangs(self) -> list[str]:
        return list(self._pending_gangs)

    def _try_place_gang(self, gang: Gang, members: list[Workload]) -> GangPlacement:
        free = {n: s.free for n, s in self._nodes.items()}
        plan = self._plan_gang(members, free, spread=gang.spread)
        if plan is None:
            return GangPlacement(
                gang_id=gang.id,
                status=PlacementStatus.PENDING,
                reason="insufficient free capacity for all replicas",
            )
        for m in members:
            self._place_on(m, plan[m.id])
        self._gangs[gang.id] = gang
        return GangPlacement(gang_id=gang.id, status=PlacementStatus.PLACED, nodes=plan)

    def _plan_gang(
        self, members: list[Workload], free: dict[str, Resources], *, spread: bool
    ) -> dict[str, str] | None:
        """Best-fit each replica against a scratch copy of ``free``; None if any replica fails."""
        scratch = dict(free)
        used: set[str] = set()
        plan: dict[str, str] = {}
        for m in members:
            best: tuple[float, str] | None = None
            for name, s in self._nodes.items():
                if spread and name in used:
                    continue
                if not (s.node.schedulable and _matches(s.node, m)):
                    continue
                if not _fits(m.request, scratch[name]):
                    continue
                score = _leftover_share(scratch[name], m.request, s.node.capacity)
                if best is None or (score, name) < best:
                    best = (score, name)
            if best is None:
                return None
            node_name = best[1]
            plan[m.id] = node_name
            scratch[node_name] = scratch[node_name] - m.request
            used.add(node_name)
        return plan

    def placed_on(self, node_name: str) -> list[str]:
        return sorted(wid for wid, (_, n) in self._placed.items() if n == node_name)

    def workload(self, workload_id: str) -> Workload:
        if workload_id in self._placed:
            return self._placed[workload_id][0]
        if workload_id in self._pending:
            return self._pending[workload_id]
        raise UnknownWorkloadError(workload_id)

    def node_of(self, workload_id: str) -> str | None:
        entry = self._placed.get(workload_id)
        return entry[1] if entry else None

    def release(self, workload_id: str) -> None:
        if workload_id in self._pending:
            del self._pending[workload_id]
            return
        try:
            w, node_name = self._placed.pop(workload_id)
        except KeyError:
            raise UnknownWorkloadError(workload_id) from None
        self._nodes[node_name].remove(w.request)
        self._usage[w.tenant] = self._usage[w.tenant] - w.request

    def drain_pending(self) -> list[Placement]:
        """Retry pending work (singles and gangs), highest priority first, then FIFO.

        Returns placements for single workloads and for every member of each placed gang.
        """
        # Preempted victims have no sequence number (0), so they resume first within their priority.
        queue: list[tuple[int, int, str, Workload | Gang]] = [
            (-w.priority.rank, self._seq.get(wid, 0), wid, w) for wid, w in self._pending.items()
        ]
        queue += [
            (-g.priority.rank, self._seq.get(gid, 0), gid, g)
            for gid, g in self._pending_gangs.items()
        ]
        placed: list[Placement] = []
        for _, _, item_id, item in sorted(queue, key=lambda q: (q[0], q[1], q[2])):
            if isinstance(item, Gang):
                gp = self._try_place_gang(item, item.members())
                if gp.status is PlacementStatus.PLACED:
                    del self._pending_gangs[item_id]
                    placed += [
                        Placement(workload_id=mid, status=PlacementStatus.PLACED, node=node)
                        for mid, node in gp.nodes.items()
                    ]
                continue
            p = self._try_place(item)
            if p.status is PlacementStatus.PLACED:
                del self._pending[item_id]
                placed.append(p)
        return placed

    # ---- internals ----------------------------------------------------------
    def _admission_error(self, w: Workload) -> str | None:
        quota = self._quotas.get(w.tenant)
        if quota is not None and not (self.tenant_usage(w.tenant) + w.request).fits_within(quota):
            return f"tenant {w.tenant!r} quota exceeded"
        could_ever_fit = any(
            s.node.schedulable and _fits(w.request, s.node.capacity) and _matches(s.node, w)
            for s in self._nodes.values()
        )
        if not could_ever_fit:
            return "no node can satisfy this request"
        return None

    def _try_place(self, w: Workload) -> Placement:
        r = w.request
        best: tuple[float, str] | None = None
        for name, s in self._nodes.items():
            if not (s.node.schedulable and _fits(r, s.free) and _matches(s.node, w)):
                continue
            score = _leftover_share(s.free, r, s.node.capacity)
            if r.gpus == 0 and s.node.capacity.gpus:
                score += GPU_HOARDING_PENALTY
            if best is None or (score, name) < best:
                best = (score, name)
        if best is None:
            return Placement(
                workload_id=w.id,
                status=PlacementStatus.PENDING,
                reason="insufficient free capacity",
            )
        return self._place_on(w, best[1])

    def _place_on(self, w: Workload, node_name: str, preempted: tuple[str, ...] = ()) -> Placement:
        self._nodes[node_name].add(w.request)
        self._usage[w.tenant] = self.tenant_usage(w.tenant) + w.request
        self._placed[w.id] = (w, node_name)
        logger.info("placed", extra={"workload": w.id, "node": node_name})
        return Placement(
            workload_id=w.id, status=PlacementStatus.PLACED, node=node_name, preempted=preempted
        )

    def _try_preempt(self, w: Workload) -> Placement | None:
        """Evict strictly-lower-priority work from one node so ``w`` fits.

        Per node, victims are taken lowest priority first, then largest first, until ``w``
        fits. Across nodes the plan with the lowest highest-victim priority wins, then the
        fewest victims, then node name. Victims return to the pending queue.
        """
        plans: list[tuple[int, int, str, list[str]]] = []
        for name, s in self._nodes.items():
            if not (s.node.schedulable and _matches(s.node, w)):
                continue
            if not w.request.fits_within(s.node.capacity):
                continue
            candidates = sorted(
                (
                    (victim, wid)
                    for wid, (victim, n) in self._placed.items()
                    if n == name and victim.priority.rank < w.priority.rank
                ),
                key=lambda vw: (
                    vw[0].priority.rank,
                    -vw[0].request.total_share(s.node.capacity),
                    vw[1],
                ),
            )
            free, victims = s.free, []
            for victim, wid in candidates:
                if w.request.fits_within(free):
                    break
                free = free + victim.request
                victims.append(wid)
            if victims and w.request.fits_within(free):
                worst = max(self._placed[v][0].priority.rank for v in victims)
                plans.append((worst, len(victims), name, victims))
        if not plans:
            return None
        _, _, node_name, victims = min(plans)
        for wid in victims:
            victim, _ = self._placed[wid]
            self.release(wid)
            self._pending[wid] = victim
            logger.info("preempted", extra={"workload": wid, "by": w.id, "node": node_name})
        return self._place_on(w, node_name, tuple(victims))
