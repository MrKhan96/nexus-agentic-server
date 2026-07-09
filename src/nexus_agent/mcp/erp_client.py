"""ERP transport: turns a :class:`ToolSpec` + arguments into a real (or mocked)
HTTP call, and manages the full JWT lifecycle described in the spec (AUTH-01..05).

Responsibilities
----------------
* Authenticate on first use and cache the JWT; refresh 5 min before expiry.
* On 401, re-authenticate once and retry (AUTH-03).
* Fill ``{tenantId}`` from the JWT - never from the prompt (tenant isolation).
* Map HTTP failures to :class:`ApiError` and never leak the JWT (AUTH-04).
* Retry idempotent calls on transient network/5xx errors with backoff.
* ``mode`` selects live / mock / auto (live with mock fallback).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from dateutil import parser as dateparser

from ..config import settings
from .errors import ApiError
from .mock_backend import MockERPBackend
from .spec import ParamIn, ToolSpec


@dataclass(slots=True)
class ApiCall:
    """Transparency record attached to every agent response (AGT-10)."""

    method: str
    url: str
    status: int
    duration_ms: int = 0
    ok: bool = True


@dataclass(slots=True)
class Session:
    token: Optional[str] = None
    expires_at: Optional[datetime] = None
    tenant_id: Optional[str] = None
    user: dict[str, Any] = field(default_factory=dict)

    def valid(self, skew_seconds: int = 300) -> bool:
        if not self.token or not self.expires_at:
            return False
        remaining = (self.expires_at - datetime.now(timezone.utc)).total_seconds()
        return remaining > skew_seconds


class NexusERPClient:
    def __init__(
        self,
        mode: Optional[str] = None,
        *,
        token: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> None:
        self.mode = mode or settings.erp_mode
        self.session = Session()
        # AUTH-05: a caller may inject a per-user JWT (each session its own,
        # role-scoped token) instead of using the shared service account.
        self._injected_token = token
        if token:
            self.session.token = token
            self.session.tenant_id = tenant_id
            # far-future expiry; the backend enforces the real one, and a 401
            # simply surfaces an "expired session" to that user.
            self.session.expires_at = datetime.now(timezone.utc) + timedelta(days=3650)
        self._mock = MockERPBackend() if self.mode in {"mock", "auto"} else None
        self._using_mock = self.mode == "mock"
        self._http: Optional[httpx.AsyncClient] = None
        self._lock = asyncio.Lock()

    # -- lifecycle -----------------------------------------------------------
    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                base_url=settings.erp_api_root, timeout=settings.erp_request_timeout
            )
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    @property
    def using_mock(self) -> bool:
        return self._using_mock

    # -- auth ----------------------------------------------------------------
    async def ensure_auth(self) -> None:
        """Login or refresh so a valid token is always available (AUTH-01/02)."""
        async with self._lock:
            if self.session.valid():
                return
            await self._login()

    async def _login(self) -> None:
        body = {
            "email": settings.erp_email,
            "password": settings.erp_password,
            "tenantSlug": settings.erp_tenant_slug,
        }
        if self._using_mock:
            status, data = self._mock.handle("POST", "/auth/login", {}, body)
        else:
            try:
                status, data = await self._raw("POST", "/auth/login", {}, body,
                                               authed=False, idempotent=False)
            except httpx.TransportError as exc:
                if self.mode == "auto" and self._mock is not None:
                    self._using_mock = True
                    status, data = self._mock.handle("POST", "/auth/login", {}, body)
                else:
                    raise ApiError(status=0, kind="network",
                                   message="Could not reach the ERP backend for authentication.") from exc
        if status != 200:
            raise ApiError.from_status(status, data)
        self.session.token = data.get("accessToken")
        exp = data.get("expiresAt")
        self.session.expires_at = dateparser.isoparse(exp) if exp else None
        if self.session.expires_at and self.session.expires_at.tzinfo is None:
            self.session.expires_at = self.session.expires_at.replace(tzinfo=timezone.utc)
        user = data.get("user", {}) or {}
        self.session.user = user
        self.session.tenant_id = user.get("tenantId")

    # -- execution -----------------------------------------------------------
    async def execute(self, spec: ToolSpec, args: dict[str, Any]) -> tuple[Any, ApiCall]:
        """Execute one tool. Returns ``(data, ApiCall)`` or raises :class:`ApiError`."""
        needs_auth = spec.domain not in {"onboarding"} and spec.name != "login"
        if needs_auth:
            await self.ensure_auth()

        path, query, body = self._bind(spec, args)
        started = datetime.now(timezone.utc)
        status, data = await self._request(spec, path, query, body, needs_auth)

        # 401 -> re-auth once and retry (AUTH-03)
        if status == 401 and needs_auth:
            if self._injected_token:
                # Per-user token expired; don't silently fall back to the
                # service account (would break role scoping / tenant isolation).
                raise ApiError(status=401, kind="unauthorized",
                               message="Your session token has expired. Please sign in again.")
            self.session = Session()
            await self.ensure_auth()
            status, data = await self._request(spec, path, query, body, needs_auth)

        duration = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        call = ApiCall(method=spec.method, url=path, status=status,
                       duration_ms=duration, ok=200 <= status < 300)
        if not call.ok:
            raise ApiError.from_status(status, data)
        return data, call

    def _bind(self, spec: ToolSpec, args: dict[str, Any]) -> tuple[str, dict, dict]:
        """Split arguments into path/query/body and interpolate the path."""
        path = spec.path
        query: dict[str, Any] = {}
        body: dict[str, Any] = {}
        for p in spec.params:
            if p.name == "tenantId":
                val = self.session.tenant_id or (self._mock._tenant_id if self._mock else "")
            else:
                val = args.get(p.name)
            if val is None:
                continue
            if p.location is ParamIn.PATH:
                path = path.replace("{" + p.name + "}", str(val))
            elif p.location is ParamIn.QUERY:
                query[p.name] = val
            else:
                body[p.name] = val
        # tenantId path token even if not a declared body/query on some routes
        if "{tenantId}" in path and self.session.tenant_id:
            path = path.replace("{tenantId}", self.session.tenant_id)
        return path, query, body

    async def _request(
        self, spec: ToolSpec, path: str, query: dict, body: dict, authed: bool
    ) -> tuple[int, Any]:
        if self._using_mock:
            return self._mock.handle(spec.method, path, query, body)
        try:
            return await self._raw(spec.method, path, query, body, authed=authed,
                                   idempotent=spec.idempotent)
        except httpx.TransportError as exc:
            if self.mode == "auto" and self._mock is not None:
                # Fall back to the mock backend for the rest of the session.
                self._using_mock = True
                return self._mock.handle(spec.method, path, query, body)
            raise ApiError(status=0, kind="network",
                           message=f"Could not reach the ERP backend: {exc.__class__.__name__}") from exc

    async def _raw(
        self, method: str, path: str, query: dict, body: dict,
        *, authed: bool, idempotent: bool = True,
    ) -> tuple[int, Any]:
        headers = {}
        if authed and self.session.token:
            headers["Authorization"] = f"Bearer {self.session.token}"
        client = self._client()
        attempts = 3 if idempotent else 1
        last_exc: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                resp = await client.request(
                    method, path,
                    params=query or None,
                    json=body if body and method in {"POST", "PATCH", "PUT"} else None,
                    headers=headers,
                )
                if resp.status_code >= 500 and idempotent and attempt < attempts - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                try:
                    data = resp.json() if resp.content else None
                except ValueError:
                    data = resp.text
                return resp.status_code, data
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise
        raise last_exc  # pragma: no cover
