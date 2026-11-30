"""Control-plane API through FastAPI's test client."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ai_infra import Controller, DryRunExecutor, Scheduler
from ai_infra.api import ApiConfig, create_app, hash_token
from tests.conftest import node

ALICE = {"authorization": "Bearer tok-alice"}
BOB = {"authorization": "Bearer tok-bob"}


def client() -> TestClient:
    controller = Controller(Scheduler([node("n1", cpu=4000)]), DryRunExecutor())
    cfg = ApiConfig(tenants={"alice": hash_token("tok-alice"), "bob": hash_token("tok-bob")})
    return TestClient(create_app(controller, cfg))


def submit(c: TestClient, headers: dict[str, str], id_: str, cpu: int = 2000) -> object:
    return c.post(
        "/v1/workloads", json={"id": id_, "request": {"cpu_millis": cpu}}, headers=headers
    )


def test_health_and_auth() -> None:
    c = client()
    assert c.get("/healthz").json() == {"status": "ok"}
    for headers in ({}, {"authorization": "Bearer nope"}, {"authorization": "tok-alice"}):
        r = c.get("/v1/nodes", headers=headers)
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"


def test_tenant_comes_from_token_not_body() -> None:
    c = client()
    r = submit(c, ALICE, "train")
    assert r.status_code == 201  # type: ignore[attr-defined]
    assert r.json()["status"] == "placed"  # type: ignore[attr-defined]
    spoof = c.post(
        "/v1/workloads",
        headers=BOB,
        json={"id": "x", "tenant": "alice", "request": {"cpu_millis": 1}},
    )
    assert spoof.status_code == 422  # no tenant field accepted
    assert c.get("/v1/workloads", headers=ALICE).json()["usage"]["cpu_millis"] == 2000


def test_tenants_only_see_and_cancel_their_own_work() -> None:
    c = client()
    submit(c, ALICE, "a1")
    submit(c, BOB, "b1")
    submit(c, BOB, "b2")  # queued: node full
    bob = c.get("/v1/workloads", headers=BOB).json()["workloads"]
    assert sorted((w["id"], w["status"]) for w in bob) == [("b1", "placed"), ("b2", "pending")]
    assert [w["id"] for w in c.get("/v1/workloads", headers=ALICE).json()["workloads"]] == ["a1"]
    other_tenants = c.delete("/v1/workloads/b1", headers=ALICE)
    missing = c.delete("/v1/workloads/ghost", headers=ALICE)
    own = c.delete("/v1/workloads/a1", headers=ALICE)
    assert (other_tenants.status_code, missing.status_code, own.status_code) == (404, 404, 204)
    bob = c.get("/v1/workloads", headers=BOB).json()["workloads"]
    assert all(w["status"] == "placed" for w in bob)  # b2 started when a1 freed capacity


def test_invalid_workloads_and_nodes_endpoint() -> None:
    c = client()
    assert submit(c, ALICE, "UPPER").status_code == 422  # type: ignore[attr-defined]
    zero = c.post("/v1/workloads", json={"id": "z", "request": {}}, headers=ALICE)
    assert zero.status_code == 422
    assert c.get("/v1/nodes", headers=ALICE).json() == {"n1": 0.0}


def test_requires_at_least_one_tenant() -> None:
    with pytest.raises(ValueError, match="at least one tenant"):
        create_app(Controller(Scheduler(), DryRunExecutor()), ApiConfig(tenants={}))


def test_shutdown_stops_running_workloads() -> None:
    executor = DryRunExecutor()
    controller = Controller(Scheduler([node("n1", cpu=4000)]), executor)
    app = create_app(controller, ApiConfig(tenants={"alice": hash_token("tok-alice")}))
    with TestClient(app) as c:  # context manager runs the lifespan startup/shutdown
        submit(c, ALICE, "job")
        assert executor.status("job").value == "running"
    assert executor.status("job").value == "stopped"


def test_gangs_via_api_are_tenant_scoped() -> None:
    controller = Controller(Scheduler([node("a", gpu=2), node("b", gpu=2)]), DryRunExecutor())
    cfg = ApiConfig(tenants={"alice": hash_token("tok-alice"), "bob": hash_token("tok-bob")})
    c = TestClient(create_app(controller, cfg))
    body = {"id": "train", "replicas": 2, "request": {"gpus": 2}}
    r = c.post("/v1/gangs", json=body, headers=ALICE)
    assert r.status_code == 201
    assert sorted(r.json()["nodes"].values()) == ["a", "b"]
    spoof = c.post("/v1/gangs", json=body | {"id": "x", "tenant": "alice"}, headers=BOB)
    bad = c.post("/v1/gangs", json=body | {"id": "y", "replicas": 1}, headers=BOB)
    empty = c.post("/v1/gangs", json=body | {"id": "z", "request": {}}, headers=BOB)
    assert empty.status_code == 422  # was a 500 before Gang validated its members
    others = c.delete("/v1/gangs/train", headers=BOB)
    missing = c.delete("/v1/gangs/nope", headers=ALICE)
    own = c.delete("/v1/gangs/train", headers=ALICE)
    assert (spoof.status_code, bad.status_code) == (422, 422)
    assert (others.status_code, missing.status_code, own.status_code) == (404, 404, 204)
    assert controller.scheduler.free("a").gpus == 2
