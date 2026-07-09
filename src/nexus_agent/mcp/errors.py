"""Structured API error taxonomy (maps to the PDF §1.7 error-handling table)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ApiError(Exception):
    """A normalised, user-safe error from the ERP backend.

    ``kind`` drives the agent's plain-language translation (AGT-12/13). Raw HTTP
    status codes and stack traces are never surfaced to the end user directly.
    """

    status: int
    kind: str  # validation|unauthorized|forbidden|not_found|conflict|domain|server|network
    message: str
    fields: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"[{self.kind}] {self.message}"

    @classmethod
    def from_status(cls, status: int, body: Any) -> "ApiError":
        kind = {
            400: "validation", 401: "unauthorized", 403: "forbidden", 404: "not_found",
            409: "conflict", 422: "domain", 500: "server",
        }.get(status, "server" if status >= 500 else "validation")
        message, fields = _extract(body)
        return cls(status=status, kind=kind, message=message or f"HTTP {status}", fields=fields)


def _extract(body: Any) -> tuple[str, dict[str, str]]:
    if isinstance(body, dict):
        msg = body.get("message") or body.get("error") or body.get("detail") or ""
        fields = body.get("errors") or body.get("fields") or {}
        if not isinstance(fields, dict):
            fields = {}
        return str(msg), {str(k): str(v) for k, v in fields.items()}
    return (str(body)[:300] if body else ""), {}
