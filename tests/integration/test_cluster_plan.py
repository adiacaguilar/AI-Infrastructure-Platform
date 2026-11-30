import json
import pathlib

import pytest
from pydantic import ValidationError

from ai_infra import ClusterPlan, PlacementStatus
from ai_infra import spec as spec_module

EXAMPLE = pathlib.Path(__file__).resolve().parents[2] / "examples" / "cluster.json"


def test_example_plan_produces_expected_placements() -> None:
    placements, scheduler = ClusterPlan.load(EXAMPLE).run()
    by_id = {p.workload_id: p for p in placements}
    assert by_id["train-llm"].node == "gpu-a100-1"
    assert by_id["serve-embed"].node == "gpu-l4-1"
    assert by_id["etl-batch"].node in {"cpu-1", "cpu-2"}
    # research already holds its full 8-GPU quota via train-llm
    assert by_id["eval-sweep"].status is PlacementStatus.REJECTED
    assert by_id["eval-sweep"].reason == "tenant 'research' quota exceeded"
    assert by_id["too-big"].status is PlacementStatus.REJECTED
    assert scheduler.utilisation()["gpu-a100-1"] == 1.0


def test_duplicate_node_names_rejected(tmp_path: pathlib.Path) -> None:
    n = {"name": "n", "capacity": {"cpu_millis": 1}}
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"nodes": [n, n]}))
    with pytest.raises(ValidationError, match="unique"):
        ClusterPlan.load(path)


def test_oversized_spec_rejected_before_parsing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spec_module, "MAX_SPEC_BYTES", 10)
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"nodes": []}))
    with pytest.raises(ValueError, match="limit"):
        ClusterPlan.load(path)
