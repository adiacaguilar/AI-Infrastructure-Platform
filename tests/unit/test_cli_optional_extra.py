import json
import pathlib
import sys

import pytest
import uvicorn

from ai_infra import cli
from ai_infra.api import hash_token


def test_serve_explains_missing_api_extra(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    assert cli.main(["serve", "x.json", "--tenants", "t.json"]) == 2
    assert "needs the 'api' extra" in capsys.readouterr().err


def test_serve_builds_app_and_hands_it_to_uvicorn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append({"app": app, **kw}))
    tenants = tmp_path / "tenants.json"
    tenants.write_text(json.dumps({"tenants": {"alice": hash_token("t")}}))
    plan = pathlib.Path(__file__).resolve().parents[2] / "examples" / "cluster.json"
    assert cli.main(["serve", str(plan), "--tenants", str(tenants), "--port", "9999"]) == 0
    assert calls[0]["host"] == "127.0.0.1"
    assert calls[0]["port"] == 9999
