"""Tests for the extensibility (plugins) and RBAC (role-aware agent) systems."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from nexus_agent.access.policy import AccessPolicy  # noqa: E402
from nexus_agent.harness.harness import Harness  # noqa: E402
from nexus_agent.llm.deepseek import LLMResponse  # noqa: E402
from nexus_agent.mcp.mock_backend import MockERPBackend  # noqa: E402
from nexus_agent.mcp.registry import ToolRegistry  # noqa: E402
from nexus_agent.plugins.loader import load_plugins  # noqa: E402


CONFIG_DIR = os.path.join(os.path.dirname(__file__), "..", "config")


class _StubLLM:
    async def complete(self, messages, **kw):
        return LLMResponse(content="ok")

    async def aclose(self):
        pass


# ---- plugin loading --------------------------------------------------------
def test_plugins_load_from_config():
    bundle = load_plugins(CONFIG_DIR, mode="mock", mock=MockERPBackend())
    assert not bundle.errors, bundle.errors
    names = {s.name for s in bundle.specs}
    assert {"create_ticket", "list_tickets", "close_ticket"} <= names
    assert "helpdesk" in bundle.clients
    assert any(w.name == "employee-onboarding" for w in bundle.skills)
    # plugin tools carry their integration + module
    ticket = next(s for s in bundle.specs if s.name == "create_ticket")
    assert ticket.integration == "helpdesk" and ticket.module == "helpdesk"
    assert ticket.mutation is True


@pytest.mark.asyncio
async def test_plugin_tool_dispatches_via_registry():
    bundle = load_plugins(CONFIG_DIR, mode="mock", mock=MockERPBackend())
    from nexus_agent.mcp.erp_client import NexusERPClient
    reg = ToolRegistry(NexusERPClient(mode="mock"),
                       extra_specs=bundle.specs, integration_clients=bundle.clients)
    data, call = await reg.dispatch("create_ticket",
                                    {"subject": "laptop", "description": "new hire"})
    assert call.status in (200, 201)
    assert reg.spec("create_ticket") is not None


# ---- RBAC policy -----------------------------------------------------------
def test_access_policy_heuristics_and_overrides():
    pol = AccessPolicy()
    # unknown/none => full (dev / service account)
    assert not pol.resolve(None).read_only
    # heuristic Module.Action
    g = pol.resolve(["Sales.Viewer"])
    assert "sales" in g.read_modules and "sales" not in g.manage_modules and g.read_only
    g2 = pol.resolve(["HR.Manager"])
    assert "hr" in g2.manage_modules
    # super role
    assert not pol.resolve(["Enterprise.Manager"]).read_only
    # roles.yaml override (Auditor = read everything, manage nothing)
    a = pol.resolve(["Auditor"])
    assert a.read_only and "sales" in a.read_modules and "hr" in a.read_modules


# ---- RBAC applied to tool scoping -----------------------------------------
def _tool_names(harness, text):
    intent = harness.intent.identify(text)
    return {t["function"]["name"] for t in harness.agent._scoped_tools(intent)}


@pytest.mark.asyncio
async def test_rbac_scopes_tools_per_role():
    # Full admin sees org mutations.
    admin = Harness.build(mode="mock", llm=_StubLLM(), roles=["Enterprise.Manager"])
    names = _tool_names(admin, "create a division called Ops")
    assert "create_division" in names

    # Sales viewer: no org tools at all, and no sales mutations.
    viewer = Harness.build(mode="mock", llm=_StubLLM(), roles=["Sales.Viewer"])
    vn = _tool_names(viewer, "create a lead named Acme")
    assert "create_division" not in vn          # org module hidden entirely
    assert "create_lead" not in vn              # sales is read-only for this role
    assert "list_leads" in vn                   # but reads are allowed

    # Helpdesk agent (via roles.yaml): manage helpdesk, read hr, no hr writes.
    hd = Harness.build(mode="mock", llm=_StubLLM(), roles=["Helpdesk.Agent"])
    hn = _tool_names(hd, "open a ticket for the new hire")
    assert "create_ticket" in hn                # plugin tool, helpdesk manage
    assert "create_employee" not in hn          # hr is read-only for this role

    for h in (admin, viewer, hd):
        await h.aclose()
