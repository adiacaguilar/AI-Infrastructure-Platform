"""Baseline placement policies for S1.

Each baseline reuses the real Scheduler (admission, exact accounting, queue) and only swaps the
node-choice rule, so differences come from the policy and nothing else.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from ai_infra import Node, Placement, PlacementStatus, Scheduler, Workload
from ai_infra.scheduler import _fits, _leftover_share, _matches

Chooser = Callable[[Scheduler, Workload, list[str]], str]


class PolicyScheduler(Scheduler):
    def __init__(self, nodes: list[Node], choose: Chooser) -> None:
        super().__init__(nodes)
        self._choose = choose
        self._order = [n.name for n in nodes]  # trace order, for first-fit

    def _try_place(self, w: Workload) -> Placement:
        feasible = [
            name
            for name in self._order
            if self._nodes[name].node.schedulable
            and _fits(w.request, self.free(name))
            and _matches(self._nodes[name].node, w)
        ]
        if not feasible:
            return Placement(
                workload_id=w.id, status=PlacementStatus.PENDING, reason="insufficient capacity"
            )
        return self._place_on(w, self._choose(self, w, feasible))


def _leftover(s: Scheduler, w: Workload, name: str) -> float:
    return _leftover_share(s.free(name), w.request, s._nodes[name].node.capacity)


def first_fit(s: Scheduler, w: Workload, feasible: list[str]) -> str:  # noqa: ARG001
    return feasible[0]


def best_fit_no_penalty(s: Scheduler, w: Workload, feasible: list[str]) -> str:
    return min(feasible, key=lambda n: (_leftover(s, w, n), n))


def worst_fit(s: Scheduler, w: Workload, feasible: list[str]) -> str:
    """Spread: most capacity left after placement (like Kubernetes' LeastAllocated)."""
    return min(feasible, key=lambda n: (-_leftover(s, w, n), n))


def random_fit(seed: int) -> Chooser:
    rng = random.Random(seed)  # noqa: S311 - simulation, not security

    def choose(s: Scheduler, w: Workload, feasible: list[str]) -> str:  # noqa: ARG001
        return rng.choice(feasible)

    return choose
