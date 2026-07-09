"""In-memory fake ERP backend - the offline *backup* path.

This is intentionally lightweight: it implements generic CRUD keyed by resource
path plus auth/health, so the agent and every demo prompt work with zero network
access. It is NOT the primary integration target (the real ERP API is), but it
keeps demos alive if the backend is unreachable and powers deterministic tests.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class MockERPBackend:
    """A dictionary-backed stand-in for the Nexus Finance ERP."""

    def __init__(self) -> None:
        # resource-path -> {id -> record}
        self._store: dict[str, dict[str, dict[str, Any]]] = {}
        self._tenant_id = "mock-tenant-0001"
        self._seed()

    # -- lifecycle -----------------------------------------------------------
    def _seed(self) -> None:
        self._insert("/entities", {"slug": "nexus-uk", "name": "Nexus UK Ltd",
                                    "country": "GB", "currency": "GBP", "status": "Active"})
        self._insert("/enterprise/divisions", {"code": "CONS", "name": "Consumer Products"})
        self._insert("/enterprise/business-units", {"code": "EMEA-OPS", "name": "EMEA Operations",
                                                    "unitType": "Standard"})

    def _insert(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        rec = dict(body)
        rec.setdefault("id", str(uuid.uuid4()))
        rec.setdefault("createdAt", _now_iso())
        self._store.setdefault(path, {})[rec["id"]] = rec
        return rec

    # -- request dispatch ----------------------------------------------------
    def handle(
        self, method: str, path: str, query: dict[str, Any], body: dict[str, Any]
    ) -> tuple[int, Any]:
        """Return ``(status_code, json_body)`` for a simulated request."""
        # Auth / meta -------------------------------------------------------
        if path == "/auth/login":
            return 200, {
                "accessToken": "mock." + uuid.uuid4().hex,
                "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=24))
                .replace(microsecond=0).isoformat(),
                "user": {"id": "mock-user-0001", "email": body.get("email"),
                         "tenantId": self._tenant_id, "roles": ["Enterprise.Manager"]},
            }
        if path == "/auth/me":
            return 200, {"id": "mock-user-0001", "tenantId": self._tenant_id,
                         "email": "agenticrun@nexusaifirst.com", "roles": ["Enterprise.Manager"]}
        if path == "/health":
            return 200, {"status": "healthy", "timestamp": _now_iso()}
        if path == "/onboarding/check-slug":
            taken = {"agentrun"}
            return 200, {"available": query.get("input") not in taken}
        if path == "/permissions":
            return 200, {"items": [{"category": "Enterprise", "permissions": ["Enterprise.Read", "Enterprise.Manage"]}]}

        # Normalise tenant-scoped paths to a shared collection ---------------
        norm = self._normalise(path)
        coll_path, resource_id, subresource = norm

        # Collection-level --------------------------------------------------
        if resource_id is None:
            if method == "GET":
                items = list(self._store.get(coll_path, {}).values())
                items = self._filter(items, query)
                return 200, {"items": items, "totalCount": len(items), "page": 1, "pageSize": 50}
            if method == "POST":
                if self._duplicate_code(coll_path, body):
                    return 409, {"message": f"An entity with code '{body.get('code')}' already exists."}
                return 201, self._insert(coll_path, {**body, "status": "Active"})

        # Item-level --------------------------------------------------------
        else:
            coll = self._store.get(coll_path, {})
            rec = coll.get(resource_id)
            if subresource in {"deactivate"} and method == "PATCH":
                if not rec:
                    return 404, {"message": "Entity not found."}
                rec["status"] = "Inactive"
                return 200, rec
            if subresource == "close" and method == "PATCH":
                if not rec:
                    return 404, {"message": "Assignment not found."}
                rec["effectiveTo"] = body.get("closingDate") or _now_iso()[:10]
                return 200, rec
            if rec is None and method in {"GET", "PATCH", "DELETE"}:
                return 404, {"message": "Entity not found."}
            if method == "GET":
                return 200, rec
            if method in {"PATCH", "PUT"}:
                rec.update({k: v for k, v in body.items() if v is not None})
                if subresource:
                    rec["lastAction"] = subresource
                return 200, rec
            if method == "POST":
                # custom item action (e.g. .../{id}/convert, .../{id}/assign)
                return 200, {**rec, "action": subresource or "action", **body}
            if method == "DELETE":
                coll.pop(resource_id, None)
                return 204, None

        return 400, {"message": f"Unsupported operation {method} {path}"}

    # -- helpers -------------------------------------------------------------
    def _normalise(self, path: str) -> tuple[str, str | None, str | None]:
        """Collapse tenant-scoped paths and split off id/subresource."""
        parts = [p for p in path.split("/") if p]
        # strip /tenants/{tenantId}
        if len(parts) >= 2 and parts[0] == "tenants":
            parts = parts[2:]  # drop 'tenants', '{tenantId}'
            parts = [parts[0]] + parts[1:] if parts else parts
        # rebuild, detecting an id segment (uuid-ish) after the collection
        # collection is everything up to the first id-looking token
        coll: list[str] = []
        resource_id: str | None = None
        sub: str | None = None
        for tok in parts:
            if resource_id is None and _looks_like_id(tok) and coll:
                resource_id = tok
            elif resource_id is not None:
                sub = tok
            else:
                coll.append(tok)
        coll_path = "/" + "/".join(coll)
        return coll_path, resource_id, sub

    def _filter(self, items: list[dict[str, Any]], query: dict[str, Any]) -> list[dict[str, Any]]:
        search = (query.get("search") or "").lower()
        if search:
            items = [
                r for r in items
                if search in str(r.get("name", "")).lower() or search in str(r.get("code", "")).lower()
                or search in str(r.get("slug", "")).lower()
            ]
        status = query.get("status")
        if status:
            items = [r for r in items if r.get("status") == status]
        return items[:50]

    def _duplicate_code(self, coll_path: str, body: dict[str, Any]) -> bool:
        code = body.get("code")
        if not code:
            return False
        return any(r.get("code") == code for r in self._store.get(coll_path, {}).values())


def _looks_like_id(tok: str) -> bool:
    # An id is a UUID, a mock id, or a numeric id. Hyphenated collection names
    # like "cost-centers" or "leave-requests" are NOT ids.
    return bool(_UUID_RE.fullmatch(tok)) or tok.startswith("mock") or tok.isdigit()
