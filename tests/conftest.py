from __future__ import annotations

from typing import Any

from ai_infra import Node, Resources, Workload


def res(cpu: int = 0, mem: int = 0, gpu: int = 0) -> Resources:
    return Resources(cpu_millis=cpu, memory_mib=mem, gpus=gpu)


def node(name: str, cpu: int = 8000, mem: int = 32768, gpu: int = 0, **kw: Any) -> Node:
    return Node(name=name, capacity=res(cpu, mem, gpu), **kw)


def wl(
    id_: str, cpu: int = 0, mem: int = 0, gpu: int = 0, tenant: str = "t", **kw: Any
) -> Workload:
    return Workload(id=id_, tenant=tenant, request=res(cpu, mem, gpu), **kw)
