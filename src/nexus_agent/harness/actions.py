"""Harness *actions* - the reusable behaviours the agent lives inside.

These are deterministic, model-independent building blocks the harness applies
around every LLM turn:

* **IntentIdentifier** - cheap pre-classification of the user's utterance
  (operation kind, mutation/destructive flags, target domain) before spending a
  model call, and to drive gating decisions.
* **Clarifier** - detects missing required fields / ambiguity and formulates a
  targeted clarifying question (AGT-03), instead of guessing.
* **Jitter** - two related behaviours: randomised retry backoff, and *loop-breaking
  perturbation* - when the agent repeats an identical tool call, the harness injects a
  corrective hint rather than spinning.
* **ConfirmationGate** - renders the structured "about to do X" summary and holds
  mutations until the user confirms (AGT-06/07/08).
* **RateLimiter** - enforces the 100 messages/hour/user budget (NFR Security).
"""
from __future__ import annotations

import random
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

from ..mcp.spec import ParamIn, ToolSpec

# --------------------------------------------------------------------------
# Intent identification
# --------------------------------------------------------------------------
_MUTATION_VERBS = {
    "create": ("create", "add", "make", "new", "register", "set up", "provision", "assign", "grant"),
    "update": ("update", "rename", "change", "modify", "edit", "move", "set ", "reorg"),
    "delete": ("delete", "remove", "deactivate", "revoke", "close", "end", "suspend", "drop"),
    "read": ("list", "show", "get", "what", "which", "how many", "who", "display", "find"),
}
_DESTRUCTIVE = ("delete", "remove", "deactivate", "revoke", "suspend", "drop")

_DOMAIN_HINTS = {
    "entities": ("legal entity", "legal entities"),
    "structure": ("branch", "business unit", "location"),
    "dimensions": ("division", "department", "cost center", "profit center", "region",
                   "country", "industry", "set", "shared service"),
    "assignments": ("assign", "reorg", "report to", "rolls up", "belongs to"),
    "hierarchy": ("hierarchy", "org chart", "node", "tree", "rollup"),
    "users": ("user", "role assignment"),
    "rbac": ("role", "permission"),
    "onboarding": ("tenant", "onboard", "signup", "sign up"),
    "hr": ("employee", "staff", "personnel", "leave", "time off", "time-off",
           "position", "hire", "headcount", "vacation"),
    "pm": ("project", "task", "milestone", "sprint", "deadline", "backlog"),
    "sales": ("customer", "lead", "opportunity", "deal", "pipeline", "crm",
              "account", "prospect", "quote"),
}


@dataclass(slots=True)
class Intent:
    operation: str            # create|update|delete|read|unknown
    is_mutation: bool
    is_destructive: bool
    mentions_delete: bool
    domains: list[str] = field(default_factory=list)
    confidence: float = 0.5


class IntentIdentifier:
    """Fast, deterministic first-pass classifier (no LLM call)."""

    def identify(self, text: str) -> Intent:
        t = text.lower().strip()
        op = "unknown"
        best_hits = 0
        for candidate, verbs in _MUTATION_VERBS.items():
            hits = sum(1 for v in verbs if v in t)
            if hits > best_hits:
                best_hits, op = hits, candidate
        mentions_delete = any(v in t for v in _DESTRUCTIVE)
        is_mutation = op in {"create", "update", "delete"}
        is_destructive = op == "delete" or mentions_delete
        domains = [d for d, kws in _DOMAIN_HINTS.items() if any(k in t for k in kws)]
        conf = min(0.95, 0.5 + 0.12 * best_hits + 0.1 * bool(domains))
        return Intent(op, is_mutation, is_destructive, mentions_delete, domains, conf)


# --------------------------------------------------------------------------
# Clarification (AGT-03)
# --------------------------------------------------------------------------
@dataclass(slots=True)
class Clarification:
    needed: bool
    missing: list[str] = field(default_factory=list)
    question: str = ""


class Clarifier:
    def missing_fields(self, spec: ToolSpec, args: dict[str, Any]) -> Clarification:
        missing = [
            p.name for p in spec.params
            if p.required and p.location is not ParamIn.PATH
            and (args.get(p.name) in (None, "", []))
        ]
        # tenantId is injected by the harness, never asked of the user
        missing = [m for m in missing if m != "tenantId"]
        if not missing:
            return Clarification(False)
        pretty = ", ".join(missing)
        q = (f"To {spec.description[0].lower()}{spec.description[1:].rstrip('.')}, "
             f"I still need: {pretty}. Could you provide {'these' if len(missing) > 1 else 'this'}?")
        return Clarification(True, missing, q)


# --------------------------------------------------------------------------
# Jitter / loop-breaking
# --------------------------------------------------------------------------
class Jitter:
    def __init__(self, repeat_threshold: int = 2, window: int = 8) -> None:
        self.repeat_threshold = repeat_threshold
        self._recent: deque[str] = deque(maxlen=window)

    @staticmethod
    def backoff(attempt: int, base: float = 0.5, cap: float = 8.0) -> float:
        """Exponential backoff with full jitter."""
        return random.uniform(0, min(cap, base * (2 ** attempt)))

    def signature(self, tool: str, args: dict[str, Any]) -> str:
        items = sorted((k, str(v)) for k, v in args.items())
        return tool + "|" + ";".join(f"{k}={v}" for k, v in items)

    def check(self, tool: str, args: dict[str, Any]) -> Optional[str]:
        """Record a call; if it repeats past threshold, return a corrective hint."""
        sig = self.signature(tool, args)
        self._recent.append(sig)
        count = sum(1 for s in self._recent if s == sig)
        if count > self.repeat_threshold:
            return (
                "LOOP DETECTED: you have called this exact tool with the same arguments "
                f"{count} times. Do not repeat it. Either (a) change the arguments, (b) call a "
                "different tool to gather the missing information, or (c) stop and ask the user a "
                "clarifying question."
            )
        return None

    def reset(self) -> None:
        self._recent.clear()


# --------------------------------------------------------------------------
# Confirmation gate (AGT-06/07/08/09)
# --------------------------------------------------------------------------
@dataclass(slots=True)
class PendingAction:
    tool: str
    spec: ToolSpec
    args: dict[str, Any]
    summary: str
    destructive: bool


class ConfirmationGate:
    def build(self, spec: ToolSpec, args: dict[str, Any],
              dependents: Optional[list[str]] = None) -> PendingAction:
        verb = {
            "POST": "CREATE", "PATCH": "UPDATE", "PUT": "REPLACE", "DELETE": "DELETE",
        }.get(spec.method, spec.method)
        if spec.name.startswith("deactivate"):
            verb = "DEACTIVATE"
        if spec.name.startswith("close"):
            verb = "CLOSE"
        shown = {k: v for k, v in args.items() if k != "tenantId" and v not in (None, "", [])}
        field_lines = "\n".join(f"    - {k}: {v}" for k, v in shown.items()) or "    (no fields)"
        lines = [f"Action: {verb}", f"Tool:   {spec.name}", "Fields:", field_lines]
        if spec.destructive:
            lines.append("⚠  This operation may be irreversible.")
            if dependents:
                lines.append("   Dependent entities that may be affected: " + ", ".join(dependents))
        lines.append("Proceed? (yes / no)")
        return PendingAction(spec.name, spec, args, "\n".join(lines), spec.destructive)


# --------------------------------------------------------------------------
# Rate limiting (NFR Security: 100 msgs / hour / user)
# --------------------------------------------------------------------------
class RateLimiter:
    def __init__(self, max_per_hour: int = 100) -> None:
        self.max_per_hour = max_per_hour
        self._hits: deque[float] = deque()

    def allow(self) -> bool:
        now = time.monotonic()
        cutoff = now - 3600
        while self._hits and self._hits[0] < cutoff:
            self._hits.popleft()
        if len(self._hits) >= self.max_per_hour:
            return False
        self._hits.append(now)
        return True

    def remaining(self) -> int:
        return max(0, self.max_per_hour - len(self._hits))
