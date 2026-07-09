"""Server layer: concurrent multi-user text-input API over the agent."""
from __future__ import annotations

from .sessions import SessionManager, SessionRuntime

__all__ = ["SessionManager", "SessionRuntime"]
