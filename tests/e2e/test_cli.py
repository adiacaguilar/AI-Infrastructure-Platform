import json
import os
import pathlib
import subprocess
import sys

from ai_infra import __version__

EXAMPLE = pathlib.Path(__file__).resolve().parents[2] / "examples" / "cluster.json"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ai_infra", *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=dict(os.environ),
    )


def test_version() -> None:
    assert run("--version").stdout.strip() == f"ai-infra {__version__}"


def test_plan_outputs_placements_and_utilisation() -> None:
    proc = run("plan", str(EXAMPLE))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert len(out["placements"]) == 5
    assert set(out["utilisation"]) == {"cpu-1", "cpu-2", "gpu-a100-1", "gpu-l4-1"}


def test_strict_mode_fails_on_rejection() -> None:
    assert run("plan", "--strict", str(EXAMPLE)).returncode == 1


def test_missing_and_invalid_files_exit_2(tmp_path: pathlib.Path) -> None:
    assert run("plan", str(tmp_path / "nope.json")).returncode == 2
    bad = tmp_path / "bad.json"
    bad.write_text('{"nodes": [{"name": "UPPER", "capacity": {}}]}')
    proc = run("plan", str(bad))
    assert proc.returncode == 2
    assert "invalid cluster plan" in proc.stderr


def test_hash_token_and_serve_config_errors(tmp_path: pathlib.Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "ai_infra", "hash-token"],
        input="tok\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=dict(os.environ),
    )
    assert proc.stdout.strip().startswith("sha256:")
    empty = subprocess.run(
        [sys.executable, "-m", "ai_infra", "hash-token"],
        input="\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=dict(os.environ),
    )
    assert empty.returncode == 2
    missing = run("serve", str(EXAMPLE), "--tenants", str(tmp_path / "none.json"))
    assert missing.returncode == 2


def test_plan_with_preemption_flag() -> None:
    proc = run("plan", "--preemption", str(EXAMPLE))
    assert proc.returncode == 0
    assert len(json.loads(proc.stdout)["placements"]) == 5
