"""MCP layer - tools mapped 1:1 to ERP API endpoints, plus transport & registry."""
from __future__ import annotations

from .endpoints import ALL_TOOLS, TOOLS_BY_NAME, tool_count
from .erp_client import ApiCall, NexusERPClient
from .errors import ApiError
from .registry import ResolveResult, ToolRegistry
from .spec import Param, ParamIn, ToolSpec

__all__ = [
    "ALL_TOOLS", "TOOLS_BY_NAME", "tool_count",
    "NexusERPClient", "ApiCall", "ApiError",
    "ToolRegistry", "ResolveResult",
    "ToolSpec", "Param", "ParamIn",
]
