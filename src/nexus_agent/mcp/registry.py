"""The MCP tool registry: the bridge between the LLM and every backend.

Holds the union of **built-in** ERP tools and **plugin** tools (user-added
integrations), plus a routing table of integration-name -> backend client. It:

* renders JSON-Schema tool definitions for function calling (scoped by module,
  intent-domain, an explicit exclude set, and now RBAC);
* dispatches a model-requested tool call to the correct backend client;
* resolves human entity references to UUIDs (AGT-01/02).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from ..config import settings
from ..fast import best_matches
from .endpoints import TOOLS_BY_NAME, module_of
from .erp_client import ApiCall, NexusERPClient
from .spec import ToolSpec

# Which list tool + label resolves each org entity type (AGT-01).
_RESOLVERS: dict[str, tuple[str, str]] = {
    "LegalEntity": ("list_legal_entities", "legal entity"),
    "Branch": ("list_branches", "branch"),
    "BusinessUnit": ("list_business_units", "business unit"),
    "Division": ("list_divisions", "division"),
    "Department": ("list_departments", "department"),
    "CostCenter": ("list_cost_centers", "cost center"),
    "ProfitCenter": ("list_profit_centers", "profit center"),
    "Region": ("list_regions", "region"),
    "Country": ("list_org_countries", "org country"),
    "SharedServiceCenter": ("list_shared_service_centers", "shared service center"),
    "Industry": ("list_industries", "industry"),
    "Set": ("list_sets", "set"),
    "Location": ("list_locations", "location"),
}


@dataclass(slots=True)
class ResolveResult:
    matched: Optional[dict[str, Any]]
    candidates: list[dict[str, Any]]
    ambiguous: bool

    @property
    def ok(self) -> bool:
        return self.matched is not None and not self.ambiguous


class ToolRegistry:
    def __init__(
        self,
        client: NexusERPClient,
        *,
        extra_specs: Optional[list[ToolSpec]] = None,
        integration_clients: Optional[dict[str, Any]] = None,
    ) -> None:
        self.client = client
        self._specs: dict[str, ToolSpec] = dict(TOOLS_BY_NAME)
        for s in (extra_specs or []):
            self._specs[s.name] = s
        # integration name -> backend client (all satisfy `async execute(spec, args)`)
        self._clients: dict[str, Any] = {"nexus": client}
        self._clients.update(integration_clients or {})

    # -- introspection -------------------------------------------------------
    def count(self) -> int:
        return len(self._specs)

    def spec(self, name: str) -> Optional[ToolSpec]:
        return self._specs.get(name)

    def all_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def mutating_tool_names(self) -> set[str]:
        return {s.name for s in self._specs.values() if s.mutation}

    def module_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for s in self._specs.values():
            out[module_of(s)] = out.get(module_of(s), 0) + 1
        return out

    def integration_modules(self) -> set[str]:
        """Modules contributed by plugin integrations (non-core-ERP tools)."""
        return {module_of(s) for s in self._specs.values() if s.integration != "nexus"}

    # -- schema --------------------------------------------------------------
    def schemas(
        self,
        domains: Optional[set[str]] = None,
        exclude: Optional[set[str]] = None,
        modules: Optional[set[str]] = None,
    ) -> list[dict[str, Any]]:
        """Render tool schemas, filtered by enabled modules, intent domains, and
        an explicit exclude set (used for RBAC + read-only)."""
        exclude = exclude or set()
        if modules is None:
            modules = settings.module_allowlist  # None => all
        out = []
        for t in self._specs.values():
            if t.name in exclude:
                continue
            if modules is not None and module_of(t) not in modules:
                continue
            if domains and t.domain not in domains:
                continue
            out.append(t.to_openai_tool())
        return out

    # -- dispatch ------------------------------------------------------------
    async def dispatch(self, name: str, args: dict[str, Any]) -> tuple[Any, ApiCall]:
        spec = self._specs.get(name)
        if spec is None:
            raise KeyError(f"Unknown tool: {name}")
        client = self._clients.get(spec.integration) or self._clients["nexus"]
        return await client.execute(spec, args)

    # -- entity resolution (AGT-01/02) --------------------------------------
    async def resolve_entity(self, entity_type: str, reference: str, *, limit: int = 5) -> ResolveResult:
        resolver = _RESOLVERS.get(entity_type)
        if resolver is None:
            return ResolveResult(None, [], False)
        list_tool, _label = resolver
        try:
            data, _call = await self.dispatch(list_tool, {"search": reference})
        except Exception:
            data = None
        items = (data or {}).get("items", []) if isinstance(data, dict) else (data or [])

        ref_lower = reference.lower()
        for it in items:
            if str(it.get("code", "")).lower() == ref_lower or str(it.get("slug", "")).lower() == ref_lower:
                return ResolveResult(it, [it], False)

        names = [str(it.get("name") or it.get("code") or "") for it in items]
        ranked = best_matches(reference, names, limit=limit, score_cutoff=60.0)
        matched = [items[i] for i, _score in ranked]
        if not matched:
            return ResolveResult(None, [], False)
        if len(matched) == 1:
            return ResolveResult(matched[0], matched, False)
        top_score = ranked[0][1]
        second = ranked[1][1] if len(ranked) > 1 else 0
        if top_score - second >= 20:
            return ResolveResult(matched[0], matched, False)
        return ResolveResult(None, matched, True)
