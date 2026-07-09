"""Offline smoke tests - no network, no DeepSeek key required.

Covers the deterministic core: endpoint table, fast matcher/tokenizer, harness
actions, the mock ERP transport, and a full agent turn driven by a stub LLM
(read query, then a confirm-gated create).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from nexus_agent.fast import best_matches, count_tokens, truncate_to_budget  # noqa: E402
from nexus_agent.harness.actions import (  # noqa: E402
    Clarifier, ConfirmationGate, IntentIdentifier, Jitter, RateLimiter,
)
from nexus_agent.llm.deepseek import LLMResponse, ToolCall  # noqa: E402
from nexus_agent.mcp.endpoints import TOOLS_BY_NAME, tool_count  # noqa: E402
from nexus_agent.mcp.erp_client import NexusERPClient  # noqa: E402
from nexus_agent.mcp.registry import ToolRegistry  # noqa: E402


# ---- endpoint table --------------------------------------------------------
def test_tool_table_is_comprehensive():
    assert tool_count() > 80
    for name in ["login", "create_legal_entity", "list_branches", "create_org_assignment",
                 "close_org_assignment", "add_hierarchy_node", "create_user", "list_permissions"]:
        assert name in TOOLS_BY_NAME
    # every tool renders a valid JSON-schema function
    for spec in TOOLS_BY_NAME.values():
        sch = spec.to_openai_tool()
        assert sch["type"] == "function"
        assert sch["function"]["name"] == spec.name


# ---- fast layer ------------------------------------------------------------
def test_fuzzy_and_tokens():
    choices = ["Nexus UK Ltd", "Nexus Ireland", "Acme Corp"]
    ranked = best_matches("nexus uk", choices, limit=2)
    assert ranked and ranked[0][0] == 0
    assert count_tokens("hello world") >= 1
    assert truncate_to_budget("x" * 400, 5).endswith("[truncated]")


# ---- harness actions -------------------------------------------------------
def test_intent_identifier():
    ii = IntentIdentifier()
    assert ii.identify("delete branch LON").is_destructive
    assert ii.identify("list all branches").operation == "read"
    assert ii.identify("create a division called Consumer").is_mutation


def test_clarifier_flags_missing_required():
    c = Clarifier()
    spec = TOOLS_BY_NAME["create_legal_entity"]
    res = c.missing_fields(spec, {"name": "Nexus UK"})
    assert res.needed and "slug" in res.missing


def test_confirmation_gate_and_jitter_and_ratelimit():
    gate = ConfirmationGate()
    spec = TOOLS_BY_NAME["delete_branch"]
    pend = gate.build(spec, {"id": "abc-123"}, dependents=["Location LON-HQ"])
    assert "irreversible" in pend.summary.lower()

    j = Jitter(repeat_threshold=2)  # tolerate 2 identical calls, flag the 3rd
    assert j.check("list_branches", {"search": "x"}) is None
    assert j.check("list_branches", {"search": "x"}) is None
    assert j.check("list_branches", {"search": "x"}) is not None  # loop detected

    rl = RateLimiter(max_per_hour=2)
    assert rl.allow() and rl.allow() and not rl.allow()


# ---- mock ERP transport ----------------------------------------------------
@pytest.mark.asyncio
async def test_mock_crud_roundtrip():
    client = NexusERPClient(mode="mock")
    reg = ToolRegistry(client)
    data, call = await reg.dispatch("create_division", {"code": "NEWDIV", "name": "New Division"})
    assert call.status == 201 and data["code"] == "NEWDIV"
    listing, _ = await reg.dispatch("list_divisions", {"search": "New Division"})
    assert any(i["code"] == "NEWDIV" for i in listing["items"])
    # duplicate code -> conflict
    from nexus_agent.mcp.errors import ApiError
    with pytest.raises(ApiError) as ei:
        await reg.dispatch("create_division", {"code": "NEWDIV", "name": "Dup"})
    assert ei.value.kind == "conflict"
    await client.aclose()


# ---- full agent turn with a stub LLM --------------------------------------
class StubLLM:
    """Scripts a sequence of LLMResponses; no network."""

    def __init__(self, script):
        self._script = list(script)
        self.calls = 0

    async def complete(self, messages, **kwargs):
        self.calls += 1
        return self._script.pop(0)

    async def aclose(self):
        pass


@pytest.mark.asyncio
async def test_agent_read_then_confirmed_create():
    from nexus_agent.harness import Harness
    from nexus_agent.harness.presets import ENTERPRISE_SAFE
    from nexus_agent.mcp.registry import ToolRegistry
    from nexus_agent.memory.context import EnterpriseContext
    from nexus_agent.observability.audit import AuditLog

    client = NexusERPClient(mode="mock")
    reg = ToolRegistry(client)
    ctx = EnterpriseContext(registry=reg)
    audit = AuditLog()

    # Turn 1: model lists divisions, then answers.
    script = [
        LLMResponse(content="", tool_calls=[ToolCall("c1", "list_divisions", {"search": "Consumer"})]),
        LLMResponse(content="There is 1 division matching: Consumer Products (CONS)."),
        # Turn 2: model wants to create a division -> should be gated for confirmation.
        LLMResponse(content="", tool_calls=[ToolCall("c2", "create_division", {"code": "OPS", "name": "Operations"})]),
        # Turn 3 (after 'yes'): narration of the executed create.
        LLMResponse(content="Created division 'Operations' (OPS)."),
    ]
    stub = StubLLM(script)
    harness = Harness(ENTERPRISE_SAFE, llm=stub, client=client, registry=reg, context=ctx, audit=audit)

    r1 = await harness.chat("show me the division Consumer Products")
    assert r1.status == "ok" and r1.api_calls and r1.api_calls[0].method == "GET"

    r2 = await harness.chat("create a division called Operations with code OPS")
    assert r2.status == "needs_confirmation" and "create" in r2.pending_summary.lower()

    r3 = await harness.chat("yes")
    assert r3.status == "ok" and r3.action_taken and r3.api_calls[0].status in (200, 201)

    await client.aclose()
