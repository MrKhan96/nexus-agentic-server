"""Multi-user server tests - concurrent sessions, isolation, non-blocking confirm.

Uses a content-driven stub LLM (no network) shared across sessions, exactly like
the real deployment shares one DeepSeek client. Proves that while one user waits
at a confirmation prompt, another user is served, and that per-session state
(conversation, pending) stays isolated.
"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from nexus_agent.llm.deepseek import LLMResponse, ToolCall  # noqa: E402
from nexus_agent.mcp.endpoints import module_counts, tool_count  # noqa: E402
from nexus_agent.server.sessions import SessionManager  # noqa: E402


class ContentStubLLM:
    """Deterministic, content-driven fake LLM (order-independent, so it works
    under interleaved concurrency)."""

    async def complete(self, messages, **kwargs):
        last = messages[-1]
        role, content = last.get("role"), (last.get("content") or "")
        if role == "user" and content.startswith("[SYSTEM]"):
            return LLMResponse(content="Done - the action completed.")
        if role == "tool":
            return LLMResponse(content="Here are the results you asked for.")
        text = content.lower()
        if "create" in text and "division" in text:
            return LLMResponse(content="", tool_calls=[
                ToolCall("t", "create_division", {"code": "OPS", "name": "Operations"})])
        if "list" in text or "how many" in text:
            return LLMResponse(content="", tool_calls=[
                ToolCall("t", "list_divisions", {})])
        return LLMResponse(content="How can I help?")

    async def aclose(self):
        pass


def test_multidomain_modules_present():
    counts = module_counts()
    for m in ("org", "hr", "pm", "sales", "admin", "core"):
        assert counts.get(m, 0) > 0
    assert tool_count() > 110  # org + hr + pm + sales


@pytest.mark.asyncio
async def test_concurrent_sessions_isolated_and_nonblocking():
    mgr = SessionManager(mode="mock", llm=ContentStubLLM(), audit_path=None)

    # User A starts a create -> gated for confirmation (lock released).
    sid_a, ra = await mgr.chat("create a division called Operations", session_id="A")
    assert ra.status == "needs_confirmation"

    # While A is pending, User B is served concurrently (read).
    sid_b, rb = await mgr.chat("how many divisions do we have?", session_id="B")
    assert rb.status == "ok" and sid_b == "B"

    # Sessions are isolated: A still pending, B not.
    assert mgr.status("A")["awaiting_confirmation"] is True
    assert mgr.status("B")["awaiting_confirmation"] is False

    # A confirms -> executes now, independent of B.
    _, ra2 = await mgr.chat("yes", session_id="A")
    assert ra2.status == "ok" and ra2.action_taken

    # Fire several sessions truly concurrently to exercise interleaving.
    results = await asyncio.gather(*[
        mgr.chat(f"how many divisions do we have?", session_id=f"S{i}") for i in range(5)
    ])
    assert all(r.status == "ok" for _sid, r in results)
    assert mgr.active_count() >= 7

    await mgr.aclose()


@pytest.mark.asyncio
async def test_new_session_id_is_minted_when_omitted():
    mgr = SessionManager(mode="mock", llm=ContentStubLLM(), audit_path=None)
    sid, resp = await mgr.chat("hello", session_id=None)
    assert sid and resp.status in {"ok", "needs_clarification"}
    assert mgr.status(sid) is not None
    await mgr.aclose()
