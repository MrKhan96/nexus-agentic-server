"""Access-control layer: role-based tool/module scoping (RBAC)."""
from __future__ import annotations

from .policy import AccessGrant, AccessPolicy

__all__ = ["AccessGrant", "AccessPolicy"]
