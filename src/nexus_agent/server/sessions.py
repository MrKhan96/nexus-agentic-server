"""Multi-user session manager for the text-input API.

Design goals
------------
* **Concurrency:** many users are served at once. Each session owns its own
  conversation, pending-confirmation state, ERP client (and JWT, AUTH-05),
  context cache, jitter and rate-limiter. Different sessions run concurrently on
  the asyncio event loop; a **per-session lock** serialises the turns *within* a
  single session so two racing messages from the same user can't corrupt state.
* **Non-blocking confirmation:** a mutation returns ``needs_confirmation`` and
  releases the lock immediately. While that user decides, every other user keeps
  being served. Their later "yes"/"no" is just the next request on that session.
* **Shared where safe:** one DeepSeek client and one audit log are shared across
  all sessions (both safe under single-threaded asyncio); everything stateful is
  per-session.
* **Lifecycle:** idle sessions are evicted after a TTL and the pool is capped.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from ..agent.schema import AgentResponse
from ..config import settings
from ..harness.harness import Harness
from ..llm.deepseek import DeepSeekClient
from ..mcp.mock_backend import MockERPBackend
from ..observability.audit import AuditLog
from ..plugins.loader import PluginBundle, load_plugins


@dataclass(slots=True)
class SessionRuntime:
    session_id: str
    harness: Harness
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    user_id: Optional[str] = None
    created_at: float = field(default_factory=time.monotonic)
    last_active: float = field(default_factory=time.monotonic)

    def touch(self) -> None:
        self.last_active = time.monotonic()

    @property
    def pending(self) -> bool:
        return self.harness.agent.session.pending is not None

    @property
    def message_count(self) -> int:
        return len(self.harness.agent.session.messages)


class SessionManager:
    def __init__(
        self,
        *,
        mode: Optional[str] = None,
        preset: Optional[str] = None,
        ttl_seconds: Optional[float] = None,
        max_sessions: Optional[int] = None,
        audit_path: Optional[str] = "audit/agent.jsonl",
        llm: Optional[DeepSeekClient] = None,
    ) -> None:
        self.mode = mode
        self.preset = preset
        self.ttl = ttl_seconds if ttl_seconds is not None else settings.session_ttl_seconds
        self.max_sessions = max_sessions or settings.max_sessions
        # shared, concurrency-safe singletons (llm injectable for testing)
        self._llm = llm or DeepSeekClient()
        self._audit = AuditLog(path=audit_path)
        # Parse plugin files ONCE; the bundle (tools + integration clients +
        # skills) is shared by every session. Its integration clients share a
        # mock backend so plugin data is consistent across the demo.
        self._plugins: PluginBundle = load_plugins(mode=mode, mock=MockERPBackend())
        self._sessions: dict[str, SessionRuntime] = {}
        self._registry_lock = asyncio.Lock()  # guards the dict only (no awaits held)

    @property
    def plugins(self) -> PluginBundle:
        return self._plugins

    def tool_count(self) -> int:
        from ..mcp.endpoints import tool_count as _builtin
        return _builtin() + len(self._plugins.specs)

    # -----------------------------------------------------------------------
    async def _get_or_create(
        self,
        session_id: Optional[str],
        *,
        user_id: Optional[str] = None,
        token: Optional[str] = None,
        tenant_id: Optional[str] = None,
        preset: Optional[str] = None,
        roles: Optional[list[str]] = None,
    ) -> SessionRuntime:
        async with self._registry_lock:
            self._evict_stale_locked()
            if session_id and session_id in self._sessions:
                rt = self._sessions[session_id]
                rt.touch()
                if roles is not None and roles != rt.harness.roles:
                    rt.harness.set_roles(roles)
                return rt
            sid = session_id or uuid.uuid4().hex
            if len(self._sessions) >= self.max_sessions:
                self._evict_oldest_locked()
            harness = Harness.build(
                preset_name=preset or self.preset,
                mode=self.mode,
                llm=self._llm,          # shared
                audit=self._audit,      # shared
                plugins=self._plugins,  # shared (parsed once)
                load_plugins_flag=False,
                token=token,            # per-user JWT (AUTH-05)
                tenant_id=tenant_id,
                roles=roles,            # per-user RBAC
            )
            rt = SessionRuntime(session_id=sid, harness=harness, user_id=user_id)
            self._sessions[sid] = rt
            return rt

    # -----------------------------------------------------------------------
    async def chat(
        self,
        message: str,
        *,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        token: Optional[str] = None,
        tenant_id: Optional[str] = None,
        preset: Optional[str] = None,
        roles: Optional[list[str]] = None,
    ) -> tuple[str, AgentResponse]:
        """Process one turn for a session. Returns ``(session_id, response)``.

        The per-session lock guarantees a single user's turns are serialised;
        other sessions proceed concurrently. The lock is held only for the
        duration of *this* turn, so a pending confirmation never blocks anyone.
        """
        rt = await self._get_or_create(
            session_id, user_id=user_id, token=token, tenant_id=tenant_id,
            preset=preset, roles=roles)
        async with rt.lock:
            rt.touch()
            resp = await rt.harness.chat(message)
            rt.touch()
        return rt.session_id, resp

    # -----------------------------------------------------------------------
    def status(self, session_id: str) -> Optional[dict]:
        rt = self._sessions.get(session_id)
        if not rt:
            return None
        return {
            "session_id": rt.session_id,
            "user_id": rt.user_id,
            "roles": rt.harness.roles,
            "access_scope": rt.harness.access_grant.describe(),
            "awaiting_confirmation": rt.pending,
            "message_count": rt.message_count,
            "preset": rt.harness.preset.name,
            "idle_seconds": round(time.monotonic() - rt.last_active, 1),
            "using_mock_backend": rt.harness.client.using_mock,
        }

    async def reset(self, session_id: str) -> bool:
        rt = self._sessions.get(session_id)
        if not rt:
            return False
        async with rt.lock:
            s = rt.harness.agent.session
            s.messages.clear()
            s.system_set = False
            s.pending = None
        return True

    async def delete(self, session_id: str) -> bool:
        async with self._registry_lock:
            rt = self._sessions.pop(session_id, None)
        if not rt:
            return False
        await rt.harness.aclose()
        return True

    def active_count(self) -> int:
        return len(self._sessions)

    # -- eviction (called while holding _registry_lock) ---------------------
    def _evict_stale_locked(self) -> None:
        now = time.monotonic()
        stale = [sid for sid, rt in self._sessions.items() if now - rt.last_active > self.ttl]
        for sid in stale:
            rt = self._sessions.pop(sid, None)
            if rt:
                asyncio.create_task(rt.harness.aclose())

    def _evict_oldest_locked(self) -> None:
        if not self._sessions:
            return
        oldest = min(self._sessions.values(), key=lambda r: r.last_active)
        rt = self._sessions.pop(oldest.session_id, None)
        if rt:
            asyncio.create_task(rt.harness.aclose())

    # -----------------------------------------------------------------------
    async def aclose(self) -> None:
        async with self._registry_lock:
            runtimes = list(self._sessions.values())
            self._sessions.clear()
        for rt in runtimes:
            await rt.harness.aclose()
        # Manager owns the shared plugin integration clients.
        for c in self._plugins.clients.values():
            await c.aclose()
        await self._llm.aclose()
