"""Workflow layer: domain playbooks (SOPs) that shape how the agent acts.

A workflow is a named, ordered plan for a recurring scenario (a reorg, a full
legal-entity stand-up, tenant onboarding). Workflows are matched against the
user's utterance and injected into the agent's context as authoritative
guidance, so the model follows the correct sequence, grouping, and safety
checks instead of improvising. They can also be executed deterministically.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(slots=True, frozen=True)
class WorkflowStep:
    order: int
    tool: str
    description: str
    group: int = 1  # steps sharing a group are confirmed together (AGT-23)


@dataclass(slots=True, frozen=True)
class Workflow:
    name: str
    description: str
    triggers: tuple[str, ...]
    steps: tuple[WorkflowStep, ...]
    notes: str = ""

    def as_guidance(self) -> str:
        lines = [f"PLAYBOOK: {self.name} - {self.description}", "Follow these steps in order:"]
        for s in self.steps:
            lines.append(f"  {s.order}. [{s.tool}] {s.description} (confirm group {s.group})")
        if self.notes:
            lines.append(f"Notes: {self.notes}")
        lines.append("Confirm each logical group with the user before executing it. "
                     "Report exactly which steps succeeded and which failed (AGT-24).")
        return "\n".join(lines)

    def matches(self, text: str) -> int:
        t = text.lower()
        return sum(1 for kw in self.triggers if kw in t)


class WorkflowRegistry:
    def __init__(self, workflows: Optional[list[Workflow]] = None) -> None:
        self._workflows: list[Workflow] = list(workflows or [])

    def register(self, wf: Workflow) -> None:
        self._workflows.append(wf)

    def all(self) -> list[Workflow]:
        return list(self._workflows)

    def match(self, text: str, min_hits: int = 1) -> Optional[Workflow]:
        best: Optional[Workflow] = None
        best_hits = min_hits - 1
        for wf in self._workflows:
            hits = wf.matches(text)
            if hits > best_hits:
                best, best_hits = wf, hits
        return best
