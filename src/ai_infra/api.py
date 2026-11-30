"""Authenticated HTTP control plane (requires the ``api`` extra).

Tenancy is **derived from the API token**, never taken from the request body: a token maps
to exactly one tenant, and a tenant can only see and cancel its own workloads. Tokens are
stored as ``sha256:<hex>`` hashes and compared in constant time.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ai_infra.controller import Controller
from ai_infra.errors import UnknownWorkloadError
from ai_infra.model import NAME, Gang, Priority, Workload
from ai_infra.resources import Resources

TOKEN_HASH_PATTERN = r"^sha256:[0-9a-f]{64}$"  # noqa: S105 - a format regex, not a credential


def hash_token(raw: str) -> str:
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


class ApiConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenants: dict[
        Annotated[str, Field(pattern=NAME)], Annotated[str, Field(pattern=TOKEN_HASH_PATTERN)]
    ]
    """tenant name → token hash"""


class WorkloadRequest(BaseModel):
    """Body of POST /v1/workloads. There is deliberately no ``tenant`` field."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=NAME)
    request: Resources
    priority: Priority = Priority.NORMAL
    gpu_model: str | None = None
    node_selector: dict[str, str] = Field(default_factory=dict, max_length=32)
    command: tuple[str, ...] = Field(default=(), max_length=256)


class GangRequest(BaseModel):
    """Body of POST /v1/gangs. As for workloads, there is no ``tenant`` field."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=NAME)
    replicas: int = Field(ge=2, le=256)
    request: Resources
    priority: Priority = Priority.NORMAL
    gpu_model: str | None = None
    node_selector: dict[str, str] = Field(default_factory=dict, max_length=32)
    spread: bool = True


def create_app(controller: Controller, config: ApiConfig) -> FastAPI:
    if not config.tenants:
        raise ValueError("at least one tenant token is required")
    tenants = dict(config.tenants)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        controller.close()  # never leave workloads running after the control plane exits

    app = FastAPI(
        title="AI Infrastructure control plane", docs_url=None, redoc_url=None, lifespan=lifespan
    )

    def tenant_of(request: Request) -> str:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        presented = hash_token(token) if scheme.lower() == "bearer" and token else ""
        found = ""
        for tenant, digest in tenants.items():  # compare against all: no early exit
            if hmac.compare_digest(presented, digest):
                found = tenant
        if not found:
            raise HTTPException(401, "invalid or missing token", {"WWW-Authenticate": "Bearer"})
        return found

    tenant_dep = Depends(tenant_of)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": exc.detail}, exc.status_code, headers=exc.headers)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/workloads", status_code=201)
    def submit(body: WorkloadRequest, tenant: str = tenant_dep) -> dict[str, Any]:
        try:
            workload = Workload(tenant=tenant, **body.model_dump())
        except ValueError as exc:
            raise HTTPException(422, f"invalid workload: {type(exc).__name__}") from exc
        placement = controller.submit(workload)
        return placement.model_dump(mode="json")

    @app.post("/v1/gangs", status_code=201)
    def submit_gang(body: GangRequest, tenant: str = tenant_dep) -> dict[str, Any]:
        try:
            gang = Gang(tenant=tenant, **body.model_dump())
        except ValueError as exc:
            raise HTTPException(422, f"invalid gang: {type(exc).__name__}") from exc
        return controller.submit_gang(gang).model_dump(mode="json")

    @app.delete("/v1/gangs/{gang_id}", status_code=204)
    def cancel_gang(gang_id: str, tenant: str = tenant_dep) -> None:
        owner = controller.scheduler.gang_tenant(gang_id)
        if owner != tenant:  # same response for "absent" and "someone else's"
            raise HTTPException(404, "gang not found")
        controller.cancel_gang(gang_id)

    @app.get("/v1/workloads")
    def list_workloads(tenant: str = tenant_dep) -> dict[str, Any]:
        s = controller.scheduler
        mine: list[dict[str, str | None]] = []
        for node in s.utilisation():
            mine += [
                {"id": wid, "status": "placed", "node": node}
                for wid in s.placed_on(node)
                if s.workload(wid).tenant == tenant
            ]
        mine += [
            {"id": wid, "status": "pending", "node": None}
            for wid in s.pending
            if s.workload(wid).tenant == tenant
        ]
        return {"tenant": tenant, "workloads": mine, "usage": s.tenant_usage(tenant).model_dump()}

    @app.delete("/v1/workloads/{workload_id}", status_code=204)
    def cancel(workload_id: str, tenant: str = tenant_dep) -> None:
        try:
            owner = controller.scheduler.workload(workload_id).tenant
        except UnknownWorkloadError:
            owner = None
        if owner != tenant:  # same response for "absent" and "someone else's"
            raise HTTPException(404, "workload not found")
        controller.cancel(workload_id)

    @app.get("/v1/nodes")
    def nodes(_: str = tenant_dep) -> dict[str, float]:
        return controller.scheduler.utilisation()

    return app
