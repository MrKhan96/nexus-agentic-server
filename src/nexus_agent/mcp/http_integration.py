"""Generic HTTP client for user-added integrations (new department services).

Built-in ERP tools run through :class:`NexusERPClient` (full JWT lifecycle). A
*plugin* integration points at some other service and executes through this lean
client: configurable base URL, optional static bearer auth (literal or from an
env var), retries, and the same `(data, ApiCall)` return contract so the registry
can route to it transparently. In ``auto``/``mock`` mode it falls back to the
shared in-memory mock backend so demos work without the real service.
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from ..config import settings
from .erp_client import ApiCall
from .errors import ApiError
from .mock_backend import MockERPBackend
from .spec import ParamIn, ToolSpec


def _safe_json(resp: "httpx.Response") -> Any:
    try:
        return resp.json() if resp.content else None
    except ValueError:
        return resp.text


class HttpIntegrationClient:
    def __init__(
        self,
        name: str,
        base_url: str,
        *,
        auth_bearer: Optional[str] = None,
        auth_bearer_env: Optional[str] = None,
        default_headers: Optional[dict[str, str]] = None,
        mode: Optional[str] = None,
        mock: Optional[MockERPBackend] = None,
        timeout: Optional[float] = None,
        bridge: bool = False,
        bridge_path: str = "/api/agent-bridge/call",
        tenant_id: Optional[str] = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        # resolve a static bearer token (literal or from the environment)
        self._token = auth_bearer or (os.environ.get(auth_bearer_env) if auth_bearer_env else None)
        self._headers = dict(default_headers or {})
        # bridge transport: wrap each call in a POST to an agent-bridge proxy
        self._bridge = bridge
        self._bridge_path = bridge_path
        self._tenant_id = tenant_id
        self.mode = mode or settings.erp_mode
        self._mock = mock if self.mode in {"mock", "auto"} else None
        self._using_mock = self.mode == "mock"
        self._http: Optional[httpx.AsyncClient] = None
        self._timeout = timeout or settings.erp_request_timeout

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self.base_url, timeout=self._timeout)
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    @property
    def using_mock(self) -> bool:
        return self._using_mock

    async def ensure_auth(self) -> None:  # parity with NexusERPClient
        return None

    async def execute(self, spec: ToolSpec, args: dict[str, Any]) -> tuple[Any, ApiCall]:
        path, query, body = self._bind(spec, args)
        started = datetime.now(timezone.utc)
        status, data = await self._request(spec, path, query, body)
        duration = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        call = ApiCall(method=spec.method, url=path, status=status,
                       duration_ms=duration, ok=200 <= status < 300)
        if not call.ok:
            raise ApiError.from_status(status, data)
        return data, call

    def _bind(self, spec: ToolSpec, args: dict[str, Any]) -> tuple[str, dict, dict]:
        path, query, body = spec.path, {}, {}
        for p in spec.params:
            val = args.get(p.name)
            if val is None:
                continue
            if p.location is ParamIn.PATH:
                path = path.replace("{" + p.name + "}", str(val))
            elif p.location is ParamIn.QUERY:
                query[p.name] = val
            else:
                body[p.name] = val
        return path, query, body

    async def _request(self, spec: ToolSpec, path: str, query: dict, body: dict) -> tuple[int, Any]:
        if self._using_mock and self._mock is not None:
            # The mock knows the real ERP path, so bridge wrapping is skipped.
            return self._mock.handle(spec.method, path, query, body)
        headers = dict(self._headers)
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        client = self._client()
        attempts = 3 if spec.idempotent else 1
        for attempt in range(attempts):
            try:
                if self._bridge:
                    envelope: dict[str, Any] = {"method": spec.method, "path": path}
                    if query:
                        envelope["query"] = query
                    if body:
                        envelope["body"] = body
                    if self._tenant_id:
                        envelope["tenantId"] = self._tenant_id
                    resp = await client.post(self._bridge_path, json=envelope, headers=headers)
                    if resp.status_code >= 500 and spec.idempotent and attempt < attempts - 1:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    # bridge-level failure (auth/disabled) -> surface as-is
                    if resp.status_code >= 400:
                        return resp.status_code, _safe_json(resp)
                    outer = _safe_json(resp) or {}
                    if isinstance(outer, dict) and "status" in outer:
                        return int(outer.get("status") or resp.status_code), outer.get("data")
                    return resp.status_code, outer
                resp = await client.request(
                    spec.method, path, params=query or None,
                    json=body if body and spec.method in {"POST", "PATCH", "PUT"} else None,
                    headers=headers,
                )
                if resp.status_code >= 500 and spec.idempotent and attempt < attempts - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                try:
                    data = resp.json() if resp.content else None
                except ValueError:
                    data = resp.text
                return resp.status_code, data
            except httpx.TransportError as exc:
                if self.mode == "auto" and self._mock is not None:
                    self._using_mock = True
                    return self._mock.handle(spec.method, path, query, body)
                if attempt < attempts - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise ApiError(status=0, kind="network",
                               message=f"Could not reach integration '{self.name}'.") from exc
        raise ApiError(status=0, kind="network", message=f"Integration '{self.name}' failed.")
