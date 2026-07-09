"""The Harness - the substrate the agent lives in.

It owns the preset, wires together the LLM, MCP registry, context cache, audit
log and the agent loop, and exposes the deterministic *actions* (intent,
clarify, jitter, confirmation, rate-limit, error translation) the agent calls.

Construct one with :meth:`Harness.build` and drive it with :meth:`chat`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..access.policy import AccessGrant, AccessPolicy
from ..config import settings
from ..llm.deepseek import DeepSeekClient
from ..mcp.errors import ApiError
from ..mcp.registry import ToolRegistry
from ..mcp.erp_client import NexusERPClient
from ..memory.context import EnterpriseContext
from ..observability.audit import AuditLog
from ..plugins.loader import PluginBundle, load_plugins
from ..workflow.domains import default_registry
from .actions import (
    Clarifier,
    ConfirmationGate,
    IntentIdentifier,
    Jitter,
    RateLimiter,
)
from .presets import HarnessPreset, get_preset

# §1.7 error-handling mapping -> plain language (AGT-12/13).
_ERROR_TEMPLATES = {
    "validation": "Some details weren't valid: {detail}. Please correct them and try again.",
    "unauthorized": "Your session expired. I re-authenticated; if this persists, please sign in again.",
    "forbidden": "You don't have permission to do that. Please contact your administrator.",
    "not_found": "I couldn't find that entity. I can list the available ones if that helps.",
    "conflict": "That conflicts with an existing record ({detail}). Please provide a unique value.",
    "domain": "That would break a business rule: {detail}.",
    "server": "The backend had a temporary problem. Please try again in a moment.",
    "network": "I couldn't reach the ERP backend. Please try again shortly.",
}


class Harness:
    def __init__(
        self,
        preset: HarnessPreset,
        *,
        llm: DeepSeekClient,
        client: NexusERPClient,
        registry: ToolRegistry,
        context: EnterpriseContext,
        audit: AuditLog,
        custom_prompt: Optional[str] = None,
        roles: Optional[list[str]] = None,
        access_policy: Optional[AccessPolicy] = None,
    ) -> None:
        self.preset = preset
        self.custom_prompt = custom_prompt
        self.llm = llm
        self.client = client
        self.registry = registry
        # RBAC: the acting user's roles -> access grant (AUTH-05).
        self.access_policy = access_policy or AccessPolicy()
        self.roles = roles
        self.access_grant: AccessGrant = self.access_policy.resolve(roles)
        self.context = context
        self.audit = audit

        # Harness actions
        self.intent = IntentIdentifier()
        self.clarifier = Clarifier()
        self.jitter = Jitter(repeat_threshold=preset.loop_repeat_threshold)
        self.confirmation = ConfirmationGate()
        self.rate_limiter = RateLimiter(settings.max_messages_per_hour)
        self.workflows = default_registry()
        self._owns_llm = True  # set False by build() when the LLM is shared
        self._owns_plugins = False  # True only when this harness loaded them itself
        self.plugins: Optional[PluginBundle] = None

        # Agent is created lazily to avoid an import cycle.
        from ..agent.agent import Agent

        self.agent = Agent(llm=llm, registry=registry, context=context, audit=audit, harness=self)

    # -----------------------------------------------------------------------
    @classmethod
    def build(
        cls,
        *,
        preset_name: Optional[str] = None,
        mode: Optional[str] = None,
        custom_prompt: Optional[str] = None,
        audit_path: Optional[str] = None,
        llm: Optional[DeepSeekClient] = None,
        audit: Optional[AuditLog] = None,
        token: Optional[str] = None,
        tenant_id: Optional[str] = None,
        roles: Optional[list[str]] = None,
        plugins: Optional[PluginBundle] = None,
        load_plugins_flag: bool = True,
    ) -> "Harness":
        """Build a harness. In the multi-user server, ``llm``, ``audit`` and the
        parsed ``plugins`` bundle are shared across sessions, while the ERP client
        (and its JWT), RBAC grant, conversation and context are per-session.
        """
        preset = get_preset(preset_name or settings.harness_preset)
        owns_llm = llm is None
        llm = llm or DeepSeekClient()
        client = NexusERPClient(mode=mode, token=token, tenant_id=tenant_id)

        owns_plugins = plugins is None and load_plugins_flag
        if plugins is None and load_plugins_flag:
            from ..mcp.mock_backend import MockERPBackend
            pmock = MockERPBackend() if (mode or settings.erp_mode) in {"mock", "auto"} else None
            plugins = load_plugins(mode=mode, mock=pmock)
        extra_specs = plugins.specs if plugins else []
        integration_clients = plugins.clients if plugins else {}

        registry = ToolRegistry(client, extra_specs=extra_specs,
                                integration_clients=integration_clients)
        context = EnterpriseContext(registry=registry)
        audit = audit or AuditLog(path=audit_path)
        h = cls(preset, llm=llm, client=client, registry=registry,
                context=context, audit=audit, custom_prompt=custom_prompt, roles=roles)
        h._owns_llm = owns_llm
        h._owns_plugins = owns_plugins
        h.plugins = plugins
        # Register user skills as workflow playbooks.
        for wf in (plugins.skills if plugins else []):
            h.workflows.register(wf)
        return h

    # -----------------------------------------------------------------------
    async def chat(self, user_text: str):
        """One conversational turn -> :class:`AgentResponse`."""
        return await self.agent.handle(user_text)

    async def warmup(self) -> None:
        """Authenticate and pre-load enterprise context (AUTH-01 / AGT-19)."""
        try:
            await self.client.ensure_auth()
        except ApiError:
            if self.client.mode == "auto":
                pass  # will fall back to mock on first call
            else:
                raise
        await self.context.warm()

    async def aclose(self) -> None:
        if self._owns_llm:
            await self.llm.aclose()
        await self.client.aclose()
        if self._owns_plugins and self.plugins:
            for c in self.plugins.clients.values():
                await c.aclose()

    def switch_preset(self, name: str) -> None:
        self.preset = get_preset(name)
        self.jitter = Jitter(repeat_threshold=self.preset.loop_repeat_threshold)
        self.agent.session.system_set = False  # rebuild system prompt with new overlay

    def set_roles(self, roles: Optional[list[str]]) -> None:
        """(Re)compute the RBAC grant for the acting user and refresh the prompt."""
        self.roles = roles
        self.access_grant = self.access_policy.resolve(roles)
        self.agent.session.system_set = False

    # -- error translation ---------------------------------------------------
    def explain_error(self, exc: ApiError) -> str:
        detail = exc.message
        if exc.fields:
            detail = "; ".join(f"{k}: {v}" for k, v in exc.fields.items())
        template = _ERROR_TEMPLATES.get(exc.kind, _ERROR_TEMPLATES["server"])
        return template.format(detail=detail or "no further detail")
