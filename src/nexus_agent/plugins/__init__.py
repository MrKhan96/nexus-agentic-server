"""User-extensible plugin system: add skills and MCP-style integrations via files."""
from __future__ import annotations

from .loader import PluginBundle, load_plugins
from .models import IntegrationDef, SkillDef, ToolDef

__all__ = ["load_plugins", "PluginBundle", "IntegrationDef", "SkillDef", "ToolDef"]
