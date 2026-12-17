"""The allocation-free hot path must make exactly the decisions of the reference rule.

v0.4.0 replaced per-node ``(free - request).total_share(capacity)`` (one validated model per
node per decision) with integer arithmetic. This test replays random mixed workloads, with
releases, against an independent re-implementation of the documented rule.
"""

from __future__ import annotations

import random

import pytest

from ai_infra import PlacementStatus, Resources, Scheduler, Workload
from ai_infra.scheduler import GPU_HOARDING_PENALTY
from tests.conftest import node, res


def reference_choice(s: Scheduler, nodes: list[str], w: Workload) -> str | None:
    best: tuple[float, str] | None = None
    for name in nodes:
        cap = s._nodes[name].node.capacity
        free = cap - s._nodes[name].allocated
        if not w.request.fits_within(free):
            continue
        score = (free - w.request).total_share(cap)
        if w.request.gpus == 0 and cap.gpus:
            score += GPU_HOARDING_PENALTY
        if best is None or (score, name) < best:
            best = (score, name)
    return best[1] if best else None


@pytest.mark.parametrize("seed", range(20))
def test_placements_match_reference_rule(seed: int) -> None:
    rng = random.Random(seed)
    nodes = [
        node(
            f"n{i}",
            cpu=rng.choice((8000, 16000, 32000, 96000)),
            mem=rng.choice((32768, 65536, 262144)),
            gpu=rng.choice((0, 0, 2, 4, 8)),
        )
        for i in range(25)
    ]
    s = Scheduler(nodes)
    names = [n.name for n in nodes]
    live: list[str] = []
    for i in range(400):
        if live and rng.random() < 0.3:
            s.release(live.pop(rng.randrange(len(live))))
            continue
        request = res(
            rng.randint(0, 16) * 500, rng.randint(0, 32) * 1024, rng.choice((0, 0, 1, 2, 8))
        )
        if request == Resources.zero():
            continue
        w = Workload(id=f"w{i}", tenant=rng.choice(("a", "b")), request=request)
        expected = reference_choice(s, names, w)
        p = s.submit(w)
        if p.status is PlacementStatus.PLACED:
            assert p.node == expected
            live.append(w.id)
        else:
            assert expected is None
            if p.status is PlacementStatus.PENDING:
                s.release(w.id)  # drop from the queue so later decisions stay comparable
    for name in names:  # cached free capacity stays consistent with allocations
        st = s._nodes[name]
        assert st.free == st.node.capacity - st.allocated


def test_tenant_usage_is_tracked_through_release() -> None:
    s = Scheduler([node("n", cpu=8000)])
    s.submit(Workload(id="a", tenant="t", request=res(1000)))
    s.submit(Workload(id="b", tenant="t", request=res(2000)))
    assert s.tenant_usage("t") == res(3000)
    s.release("a")
    assert s.tenant_usage("t") == res(2000)
    assert s.tenant_usage("nobody") == Resources.zero()
