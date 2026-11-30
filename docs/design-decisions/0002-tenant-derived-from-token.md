# ADR 0002 — Derive the tenant from the credential, never from the request

- Status: Accepted
- Date: 2026-11-30

## Context
Phase 1 accepted `tenant` as a free-text field, so quotas were only a fairness mechanism. An HTTP
control plane makes tenancy a security boundary: one tenant must not be able to consume another's
quota, read its workloads or cancel them.

## Decision
Each bearer token maps to exactly one tenant (`tenant → sha256(token)` in config). The API request
schema has **no** tenant field, and unknown fields are rejected, so a spoofed tenant gets a 422.
Every read and write is scoped to the token's tenant. Requests for another tenant's workload get
the same 404 as a nonexistent one, so the API doesn't reveal which ids exist.

## Consequences
- Quotas become enforceable per authenticated tenant.
- Token rotation means editing config and restarting; there are no scopes or expiry yet (planned with OIDC).
