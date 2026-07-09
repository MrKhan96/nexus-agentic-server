"""Harness layer: the substrate the agents live in (presets + actions)."""
from __future__ import annotations

from .actions import (
    Clarifier,
    ConfirmationGate,
    Intent,
    IntentIdentifier,
    Jitter,
    PendingAction,
    RateLimiter,
)
from .harness import Harness
from .presets import (
    AUTONOMOUS,
    ENTERPRISE_SAFE,
    FAST_BATCH,
    PRESETS,
    READ_ONLY,
    HarnessPreset,
    get_preset,
)

__all__ = [
    "Harness",
    "HarnessPreset", "get_preset", "PRESETS",
    "ENTERPRISE_SAFE", "AUTONOMOUS", "READ_ONLY", "FAST_BATCH",
    "IntentIdentifier", "Intent", "Clarifier", "Jitter",
    "ConfirmationGate", "PendingAction", "RateLimiter",
]
