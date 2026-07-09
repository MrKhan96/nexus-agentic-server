"""Nexus AI Agent - an agentic harness over the Nexus Finance ERP API.

Architecture (four layers, per the client brief):

1. **Agent layer**   (``nexus_agent.agent``)     - the reasoning loop + prompts.
2. **MCP layer**     (``nexus_agent.mcp``)       - tools mapped to ERP endpoints.
3. **Workflow layer**(``nexus_agent.workflow``)  - domain playbooks / multi-step SOPs.
4. **Harness**       (``nexus_agent.harness``)   - the substrate: presets, intent
     identification, clarification, jittering, confirmation gates, retries.
"""
from __future__ import annotations

__version__ = "0.1.0"

from .config import settings  # noqa: E402,F401
