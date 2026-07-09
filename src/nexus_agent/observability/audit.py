"""Observability: structured audit + tool-call telemetry.

Every agent interaction (read or write) is logged (spec §1.1 audit-trail, NFR
Observability). Secrets are redacted before anything is written; JWTs and
passwords never reach a log line (AUTH-04).
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

_REDACT_KEYS = {"password", "adminpassword", "token", "accesstoken", "authorization", "jwt"}


def redact(obj: Any) -> Any:
    """Recursively redact sensitive keys/values."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k.lower() in _REDACT_KEYS:
                out[k] = "***redacted***"
            else:
                out[k] = redact(v)
        return out
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str) and obj.lower().startswith("bearer "):
        return "Bearer ***redacted***"
    return obj


@dataclass(slots=True)
class ToolEvent:
    tool: str
    params: dict[str, Any]
    status: int
    duration_ms: int
    ok: bool
    ts: float = field(default_factory=time.time)
    correlation_id: Optional[str] = None


class AuditLog:
    """Append-only JSONL audit log with in-memory tail for the UI."""

    def __init__(self, path: Optional[str] = None, keep_last: int = 200) -> None:
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.recent: list[ToolEvent] = []
        self._keep = keep_last

    def record(self, event: ToolEvent) -> None:
        event.params = redact(event.params)
        self.recent.append(event)
        if len(self.recent) > self._keep:
            self.recent = self.recent[-self._keep:]
        if self.path:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(event), default=str) + "\n")

    def tool_call_count(self) -> int:
        return len(self.recent)
