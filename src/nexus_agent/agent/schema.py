"""The mandatory agent response schema (PDF §1.6).

Every agent turn - read or write - is returned in this shape so the calling
interface gets full explainability: what was said, what was done, which API
calls were made, confidence, caveats, and a suggested next step.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class ApiCallRecord(BaseModel):
    method: str
    url: str
    status: int


class AgentResponse(BaseModel):
    answer: str = Field(description="Clear, human-readable response.")
    action_taken: Optional[str] = Field(default=None, description="Null for read-only turns.")
    api_calls: list[ApiCallRecord] = Field(default_factory=list)
    sources_used: list[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    caveats: list[str] = Field(default_factory=list)
    next_step: Optional[str] = None

    # Non-schema harness metadata (not part of §1.6; useful for the UI/telemetry)
    status: Literal["ok", "needs_confirmation", "needs_clarification", "error", "rate_limited"] = "ok"
    pending_summary: Optional[str] = None

    def to_public_dict(self) -> dict[str, Any]:
        """The exact §1.6 payload (drops harness-only fields)."""
        return {
            "answer": self.answer,
            "action_taken": self.action_taken,
            "api_calls": [c.model_dump() for c in self.api_calls],
            "sources_used": self.sources_used,
            "confidence": self.confidence,
            "caveats": self.caveats,
            "next_step": self.next_step,
        }
