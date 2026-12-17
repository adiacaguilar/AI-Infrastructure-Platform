"""Shared helpers for the benchmark scripts: pinned public trace data and result files."""

from __future__ import annotations

import csv
import hashlib
import json
import pathlib
import urllib.request
from dataclasses import dataclass
from typing import Any

from ai_infra import Node, Resources, Workload

ROOT = pathlib.Path(__file__).resolve().parent
CACHE = ROOT / ".cache"
RESULTS = ROOT / "results"

# Alibaba GPU cluster trace 2023 ("Beware of Fragmentation", Weng et al., USENIX ATC '23).
# Downloaded from a pinned commit and verified by SHA-256; nothing is vendored.
TRACE_COMMIT = "3858992ca41bf92082e6d6522ddf0bebd14e838b"
TRACE_BASE = (
    f"https://raw.githubusercontent.com/alibaba/clusterdata/{TRACE_COMMIT}"
    "/cluster-trace-gpu-v2023/csv/"
)
TRACE_FILES = {
    "openb_node_list_all_node.csv": (
        "5a85c2af79c66a1efff8bbcbda430400aae56d8431370d738480967e1a9c6b15"
    ),
    "openb_pod_list_default.csv": (
        "1ee7ed79c27a3b0861cda8ddba86a004c6aba904caafa329a76ae93ca63834a8"
    ),
}


def fetch(name: str) -> pathlib.Path:
    """Return a verified local copy of a pinned trace file, downloading it once."""
    expected = TRACE_FILES[name]
    path = CACHE / name
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(TRACE_BASE + name, timeout=60) as resp:  # noqa: S310 - fixed https
            path.write_bytes(resp.read())
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        path.unlink()
        raise RuntimeError(f"{name}: sha256 {actual} != pinned {expected}")
    return path


def _dns(name: str) -> str:
    return name.lower().replace("_", "-")


def load_nodes() -> list[Node]:
    nodes = []
    with fetch("openb_node_list_all_node.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            gpus = int(r["gpu"])
            nodes.append(
                Node(
                    name=_dns(r["sn"]),
                    capacity=Resources(
                        cpu_millis=int(r["cpu_milli"]),
                        memory_mib=int(r["memory_mib"]),
                        gpus=gpus,
                    ),
                    gpu_model=_dns(r["model"]) if gpus else None,
                )
            )
    return nodes


@dataclass(frozen=True, slots=True)
class TracePod:
    workload: Workload
    gpu_milli: int  # 1000 per whole GPU; < 1000 means the pod asked for a GPU slice


def load_pods() -> list[TracePod]:
    """Pods in creation order. A fractional-GPU request is rounded up to one whole GPU."""
    pods = []
    with fetch("openb_pod_list_default.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            gpus = int(r["num_gpu"])
            pods.append(
                TracePod(
                    Workload(
                        id=_dns(r["name"]),
                        tenant="trace",
                        request=Resources(
                            cpu_millis=int(r["cpu_milli"]),
                            memory_mib=int(r["memory_mib"]),
                            gpus=gpus,
                        ),
                    ),
                    gpu_milli=int(r["gpu_milli"]) * gpus if gpus else 0,
                )
            )
    return pods


def write_result(name: str, payload: dict[str, Any]) -> pathlib.Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
