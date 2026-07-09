"""Enterprise context cache (AGT-19/20/21).

At session start the agent pre-fetches enterprise info and the top-level org
entities so it can answer meta questions ("how many branches?", "which legal
entities are active?") without redundant API calls, and resolve names to ids
locally. The cache is invalidated after any structure-changing mutation.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ..mcp.registry import ToolRegistry

# Entity domains worth pre-warming for fast local resolution + meta answers.
_PREWARM: list[tuple[str, str]] = [
    ("legal_entities", "list_legal_entities"),
    ("branches", "list_branches"),
    ("business_units", "list_business_units"),
    ("divisions", "list_divisions"),
    ("departments", "list_departments"),
    ("cost_centers", "list_cost_centers"),
    ("profit_centers", "list_profit_centers"),
    ("regions", "list_regions"),
]


@dataclass(slots=True)
class EnterpriseContext:
    registry: ToolRegistry
    ttl_seconds: float = 300.0
    enterprise_info: dict[str, Any] = field(default_factory=dict)
    entities: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    _loaded_at: float = 0.0

    async def warm(self, force: bool = False) -> None:
        if not force and self.entities and (time.monotonic() - self._loaded_at) < self.ttl_seconds:
            return
        try:
            info, _ = await self.registry.dispatch("get_enterprise_info", {})
            self.enterprise_info = info if isinstance(info, dict) else {}
        except Exception:
            self.enterprise_info = {}
        for key, tool in _PREWARM:
            try:
                data, _ = await self.registry.dispatch(tool, {"pageSize": 50})
                items = data.get("items", []) if isinstance(data, dict) else (data or [])
                self.entities[key] = items
            except Exception:
                self.entities.setdefault(key, [])
        self._loaded_at = time.monotonic()

    def invalidate(self) -> None:
        """Force a refresh on next access (AGT-20)."""
        self._loaded_at = 0.0
        self.entities.clear()

    # -- meta answers (AGT-21) ----------------------------------------------
    def count(self, key: str) -> int:
        return len(self.entities.get(key, []))

    def active(self, key: str) -> list[dict[str, Any]]:
        return [e for e in self.entities.get(key, []) if e.get("status", "Active") == "Active"]

    def summary_lines(self) -> list[str]:
        lines = []
        name = self.enterprise_info.get("name") or self.enterprise_info.get("shortName")
        if name:
            lines.append(f"Enterprise: {name}")
        for key, items in self.entities.items():
            if items:
                lines.append(f"{key.replace('_', ' ').title()}: {len(items)}")
        return lines

    def as_prompt_block(self, budget_tokens: int = 1200) -> str:
        from ..fast import truncate_to_budget

        lines = self.summary_lines()
        # include a compact index of names/codes for grounding
        for key, items in self.entities.items():
            names = ", ".join(
                f"{i.get('code') or i.get('slug') or ''}:{i.get('name', '')}".strip(":")
                for i in items[:15]
            )
            if names:
                lines.append(f"- {key}: {names}")
        return truncate_to_budget("\n".join(lines), budget_tokens)
