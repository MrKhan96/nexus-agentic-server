"""FastAPI text-input API for the Nexus Enterprise Agent.

A stateless-looking HTTP surface over stateful, concurrent conversations. Each
request names a ``session_id``; the server routes it to that session's runtime,
processes one turn, and returns the structured :class:`AgentResponse`. Many users
call ``/v1/chat`` at once and are served concurrently; a session waiting at a
confirmation prompt blocks no one.

Run:  python -m nexus_agent.server      (or: uvicorn nexus_agent.server.app:app)
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from ..config import settings
from ..mcp.endpoints import module_counts, tool_count
from .sessions import SessionManager


# ---- request / response models --------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., description="The user's natural-language instruction.")
    session_id: Optional[str] = Field(None, description="Omit to start a new conversation.")
    user_id: Optional[str] = Field(None, description="Opaque caller/user identifier.")
    auth_token: Optional[str] = Field(None, description="Per-user ERP JWT (AUTH-05). Optional.")
    tenant_id: Optional[str] = Field(None, description="Tenant id if a per-user token is supplied.")
    preset: Optional[str] = Field(None, description="Override harness preset for a new session.")
    roles: Optional[list[str]] = Field(
        None, description="The user's roles for RBAC scoping (e.g. ['HR.Manager','Sales.Viewer']). "
                          "If omitted, roles are taken from the authenticated session.")


class ChatReply(BaseModel):
    session_id: str
    status: str
    awaiting_confirmation: bool
    answer: str
    action_taken: Optional[str] = None
    api_calls: list[dict[str, Any]] = []
    sources_used: list[str] = []
    confidence: float = 1.0
    caveats: list[str] = []
    next_step: Optional[str] = None


# ---- app -------------------------------------------------------------------
def _build_manager() -> SessionManager:
    # On serverless (e.g. Vercel sets VERCEL=1) the filesystem is read-only
    # except /tmp, so default the audit log to in-memory-only there.
    default_audit = "" if os.environ.get("VERCEL") else "audit/agent.jsonl"
    return SessionManager(
        mode=None, preset=None,
        audit_path=os.environ.get("NEXUS_AUDIT_PATH", default_audit),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.manager = _build_manager()
    try:
        yield
    finally:
        await app.state.manager.aclose()


app = FastAPI(
    title="Nexus Enterprise Agent API",
    version="0.1.0",
    description="Natural-language control plane over the Nexus Enterprise Suite.",
    lifespan=lifespan,
)

# Allow the ERP frontend (and other configured origins) to call this API from a
# browser. Sessions are addressed by an explicit `session_id` in the body (not
# cookies), so credentials are not required and "*" is safe for dev.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _manager() -> SessionManager:
    # Lazy init so it also works on serverless platforms where the ASGI
    # lifespan startup may not run (e.g. Vercel functions).
    mgr = getattr(app.state, "manager", None)
    if mgr is None:
        mgr = _build_manager()
        app.state.manager = mgr
    return mgr


@app.get("/health")
async def health() -> dict[str, Any]:
    mgr = _manager()
    p = mgr.plugins
    return {
        "status": "healthy",
        "tools": mgr.tool_count(),
        "builtin_tools": tool_count(),
        "modules": module_counts(),
        "plugins": {
            "integrations": len(p.clients),
            "plugin_tools": len(p.specs),
            "skills": len(p.skills),
            "errors": p.errors,
        },
        "active_sessions": mgr.active_count(),
        "model": settings.llm_model,
    }


@app.get("/v1/modules")
async def modules() -> dict[str, Any]:
    allow = settings.module_allowlist
    return {"enabled": "all" if allow is None else sorted(allow), "counts": module_counts()}


@app.get("/v1/plugins")
async def plugins() -> dict[str, Any]:
    p = _manager().plugins
    return {
        "integrations": sorted(p.clients.keys()),
        "plugin_tool_count": len(p.specs),
        "skills": [w.name for w in p.skills],
        "loaded_files": p.loaded_files,
        "errors": p.errors,
    }


@app.post("/v1/chat", response_model=ChatReply)
async def chat(req: ChatRequest) -> ChatReply:
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="message must not be empty")
    session_id, resp = await _manager().chat(
        req.message,
        session_id=req.session_id,
        user_id=req.user_id,
        token=req.auth_token,
        tenant_id=req.tenant_id,
        preset=req.preset,
        roles=req.roles,
    )
    pub = resp.to_public_dict()
    return ChatReply(
        session_id=session_id,
        status=resp.status,
        awaiting_confirmation=resp.status == "needs_confirmation",
        **pub,
    )


@app.get("/v1/sessions/{session_id}")
async def session_status(session_id: str) -> dict[str, Any]:
    st = _manager().status(session_id)
    if st is None:
        raise HTTPException(status_code=404, detail="unknown session")
    return st


@app.post("/v1/sessions/{session_id}/reset")
async def session_reset(session_id: str) -> dict[str, Any]:
    ok = await _manager().reset(session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="unknown session")
    return {"reset": True, "session_id": session_id}


@app.delete("/v1/sessions/{session_id}")
async def session_delete(session_id: str) -> dict[str, Any]:
    ok = await _manager().delete(session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="unknown session")
    return {"deleted": True, "session_id": session_id}
