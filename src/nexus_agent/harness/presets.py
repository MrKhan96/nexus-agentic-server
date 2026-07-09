"""Harness presets - named behaviour profiles the agent 'lives in'.

A preset is a declarative bundle of guardrail + behaviour settings. Switching
preset re-tunes the whole harness (confirmation strictness, autonomy, tool
scope, temperature, loop sensitivity) without touching agent code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(slots=True, frozen=True)
class HarnessPreset:
    name: str
    description: str

    # Safety gates
    confirm_mutations: bool = True          # AGT-06
    warn_destructive: bool = True           # AGT-07
    two_turn_delete: bool = True            # AGT-08 (never delete in the mention turn)

    # Autonomy / behaviour
    autonomous: bool = False                # if True, execute confirmed multi-step plans without re-asking each step
    clarify_missing_fields: bool = True     # AGT-03
    clarify_ambiguous_entities: bool = True # AGT-02
    infer_defaults: bool = True             # AGT-05

    # Harness "actions"
    jitter_retries: bool = True             # add randomised backoff to retries
    loop_break: bool = True                 # detect repeated tool calls and perturb
    loop_repeat_threshold: int = 2          # identical calls before intervening

    # Model / budget
    temperature: float = 0.2
    max_steps: int = 12
    allowed_domains: Optional[frozenset[str]] = None  # None = all tools available
    read_only: bool = False


ENTERPRISE_SAFE = HarnessPreset(
    name="enterprise_safe",
    description="Default. Confirms every mutation, warns on destructive ops, clarifies ambiguity.",
)

AUTONOMOUS = HarnessPreset(
    name="autonomous",
    description="Executes an approved multi-step plan end-to-end, confirming per logical group only.",
    autonomous=True,
    temperature=0.15,
    max_steps=20,
)

READ_ONLY = HarnessPreset(
    name="read_only",
    description="Analyst mode. No mutating tools are exposed at all; pure Q&A over the org.",
    read_only=True,
    confirm_mutations=True,
    allowed_domains=None,
)

FAST_BATCH = HarnessPreset(
    name="fast_batch",
    description="High-volume batch profile: lower temperature, fewer clarifications, tighter loop control.",
    temperature=0.0,
    clarify_ambiguous_entities=False,
    max_steps=8,
    loop_repeat_threshold=1,
)


PRESETS: dict[str, HarnessPreset] = {
    p.name: p for p in (ENTERPRISE_SAFE, AUTONOMOUS, READ_ONLY, FAST_BATCH)
}


def get_preset(name: str) -> HarnessPreset:
    return PRESETS.get(name, ENTERPRISE_SAFE)
