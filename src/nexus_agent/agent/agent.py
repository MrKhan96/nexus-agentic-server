"""The Agent layer: the reasoning loop that lives inside the harness.

The agent drives a DeepSeek tool-calling loop, but every consequential step is
mediated by the harness actions it is given (intent, clarify, jitter, confirm,
rate-limit, audit). Confirmation is stateful across turns: a mutating call is
described and held; the *next* user turn ("yes"/"no") resolves it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from ..config import settings
from ..llm.deepseek import DeepSeekClient, LLMError
from ..mcp.endpoints import DOMAIN_TO_MODULE, module_of
from ..mcp.errors import ApiError
from ..mcp.registry import ToolRegistry
from ..memory.context import EnterpriseContext
from ..observability.audit import AuditLog, ToolEvent
from .prompts import build_system_prompt
from .schema import AgentResponse, ApiCallRecord

_YES = {"yes", "y", "confirm", "confirmed", "proceed", "go ahead", "do it", "sure",
        "ok", "okay", "yep", "yeah", "affirmative", "approve", "approved"}
_NO = {"no", "n", "cancel", "stop", "don't", "dont", "abort", "nevermind", "never mind", "decline"}


@dataclass(slots=True)
class PendingConfirm:
    tool: str
    args: dict[str, Any]
    summary: str


@dataclass(slots=True)
class AgentSession:
    messages: list[dict[str, Any]] = field(default_factory=list)
    pending: Optional[PendingConfirm] = None
    system_set: bool = False


class Agent:
    """Stateful conversational agent over the Nexus ERP."""

    def __init__(
        self,
        llm: DeepSeekClient,
        registry: ToolRegistry,
        context: EnterpriseContext,
        audit: AuditLog,
        harness: "Harness",  # noqa: F821  (avoids circular import at type-check time)
    ) -> None:
        self.llm = llm
        self.registry = registry
        self.context = context
        self.audit = audit
        self.harness = harness
        self.session = AgentSession()

    # -----------------------------------------------------------------------
    async def handle(self, user_text: str) -> AgentResponse:
        if not self.harness.rate_limiter.allow():
            return AgentResponse(
                answer="You've reached the hourly message limit (100/hour). Please try again shortly.",
                status="rate_limited", confidence=1.0,
            )

        # Resolve a pending confirmation first (AGT-06/08).
        if self.session.pending is not None:
            return await self._resolve_pending(user_text)

        await self._ensure_system_prompt()

        # Inject a domain playbook if this scenario matches one (workflow layer).
        wf = self.harness.workflows.match(user_text)
        if wf is not None:
            self.session.messages.append({"role": "system", "content": wf.as_guidance()})

        self.session.messages.append({"role": "user", "content": user_text})

        intent = self.harness.intent.identify(user_text)
        tools = self._scoped_tools(intent)
        return await self._run_loop(tools, intent_is_mutation=intent.is_mutation)

    # -----------------------------------------------------------------------
    async def _ensure_system_prompt(self) -> None:
        if self.session.system_set:
            return
        await self.context.warm()
        # If roles weren't supplied explicitly, adopt whatever the authenticated
        # session reports (service account / login response) for RBAC.
        if self.harness.roles is None:
            reported = (self.registry.client.session.user or {}).get("roles")
            if reported:
                self.harness.set_roles(list(reported))
                if self.session.system_set:  # set_roles may have flipped this
                    self.session.system_set = False
        sys = build_system_prompt(
            self.harness.preset,
            custom_prompt=self.harness.custom_prompt,
            enterprise_context=self.context.as_prompt_block(),
            using_mock=self.registry.client.using_mock,
            access_summary=self.harness.access_grant.describe(),
        )
        self.session.messages.insert(0, {"role": "system", "content": sys})
        self.session.system_set = True

    def _scoped_tools(self, intent) -> list[dict[str, Any]]:
        preset = self.harness.preset
        grant = self.harness.access_grant
        exclude: set[str] = set()

        # RBAC + read-only preset: hide mutating tools the user can't change.
        mutating = self.registry.mutating_tool_names()
        if preset.read_only:
            exclude |= mutating
        else:
            for name in mutating:
                spec = self.registry.spec(name)
                if spec and module_of(spec) not in grant.manage_modules:
                    exclude.add(name)

        # Module scope = enabled modules ∩ the user's readable modules.
        base_allow = settings.module_allowlist  # None => all enabled
        allowed = grant.read_modules if base_allow is None else (base_allow & grant.read_modules)
        allowed = allowed | {"core"}  # never hide health/auth basics

        # Intent-based *module* narrowing keeps the prompt lean without hiding
        # relevant tools: map detected domains -> modules, always keep core and
        # any plugin-integration modules (they're few and user-added). If the
        # intent maps to nothing, don't narrow (safer than guessing wrong).
        intent_modules = {DOMAIN_TO_MODULE.get(d) for d in intent.domains}
        intent_modules.discard(None)
        if intent_modules:
            modules = (intent_modules | self.registry.integration_modules() | {"core"}) & allowed
        else:
            modules = allowed

        return self.registry.schemas(exclude=exclude, modules=modules)

    # -----------------------------------------------------------------------
    async def _run_loop(self, tools: list[dict[str, Any]], *, intent_is_mutation: bool) -> AgentResponse:
        api_records: list[ApiCallRecord] = []
        sources: list[str] = []
        acted = False

        for _step in range(self.harness.preset.max_steps):
            try:
                resp = await self.llm.complete(
                    self.session.messages, tools=tools,
                    temperature=self.harness.preset.temperature,
                )
            except LLMError as exc:
                return AgentResponse(
                    answer="I couldn't reach the reasoning service just now. Please retry.",
                    status="error", caveats=[str(exc)], confidence=0.0,
                )

            if not resp.wants_tools:
                # Final natural-language answer.
                self.session.messages.append({"role": "assistant", "content": resp.content})
                return self._finalize(resp.content, api_records, sources, acted)

            # Persist the assistant tool-call turn.
            self.session.messages.append(self._assistant_tool_msg(resp))

            handled_pending = False
            for tc in resp.tool_calls:
                spec = self.registry.spec(tc.name)
                if spec is None:
                    self._tool_result(tc.id, {"error": f"unknown tool {tc.name}"})
                    continue
                if handled_pending:
                    self._tool_result(tc.id, {"skipped": "waiting on a prior confirmation"})
                    continue

                # Loop-breaking jitter.
                hint = self.harness.jitter.check(tc.name, tc.arguments)
                if hint:
                    self._tool_result(tc.id, {"error": hint})
                    continue

                # Clarify missing required fields (AGT-03).
                clar = self.harness.clarifier.missing_fields(spec, tc.arguments)
                if spec.mutation and clar.needed:
                    self._tool_result(tc.id, {"status": "needs_clarification", "missing": clar.missing})
                    return AgentResponse(answer=clar.question, status="needs_clarification",
                                         api_calls=api_records, sources_used=sources, confidence=0.6)

                # Confirmation gate for mutations (AGT-06/07/08).
                needs_confirm = spec.mutation and self.harness.preset.confirm_mutations
                if needs_confirm and not self.harness.preset.autonomous:
                    dependents = await self._dependents(spec, tc.arguments)
                    pend = self.harness.confirmation.build(spec, tc.arguments, dependents)
                    self.session.pending = PendingConfirm(tc.name, tc.arguments, pend.summary)
                    self._tool_result(tc.id, {"status": "pending_user_confirmation"})
                    handled_pending = True
                    continue

                # Execute (reads, or mutations under autonomous preset).
                rec, source = await self._execute(tc.name, tc.arguments, spec)
                if rec is not None:
                    api_records.append(rec)
                    acted = acted or spec.mutation
                if source:
                    sources.append(source)

            if self.session.pending is not None:
                p = self.session.pending
                return AgentResponse(
                    answer="Please review and confirm this action:\n\n" + p.summary,
                    status="needs_confirmation", pending_summary=p.summary,
                    api_calls=api_records, sources_used=sources, confidence=0.9,
                )

        return AgentResponse(
            answer="I wasn't able to complete this within the step budget. Could you narrow the request?",
            status="error", api_calls=api_records, sources_used=sources, confidence=0.3,
            caveats=["Reached the maximum reasoning steps for one turn."],
        )

    # -----------------------------------------------------------------------
    async def _resolve_pending(self, user_text: str) -> AgentResponse:
        p = self.session.pending
        assert p is not None
        decision = user_text.strip().lower()
        if decision in _NO or any(decision.startswith(w) for w in _NO):
            self.session.pending = None
            self.session.messages.append({"role": "user", "content": user_text})
            self.session.messages.append(
                {"role": "assistant", "content": "Understood - I cancelled that action. Nothing was changed."})
            return AgentResponse(answer="Cancelled. Nothing was changed.", action_taken=None,
                                 status="ok", confidence=1.0, next_step="Let me know what you'd like to do instead.")
        if not (decision in _YES or any(decision.startswith(w) for w in _YES)):
            return AgentResponse(
                answer="I need a clear yes or no to proceed.\n\n" + p.summary,
                status="needs_confirmation", pending_summary=p.summary, confidence=0.8,
            )

        # Confirmed -> execute deterministically.
        spec = self.registry.spec(p.tool)
        self.session.pending = None
        self.session.messages.append({"role": "user", "content": user_text})
        try:
            rec, _source = await self._execute(p.tool, p.args, spec, raise_on_error=True)
        except ApiError as exc:
            msg = self.harness.explain_error(exc)
            self.session.messages.append({"role": "assistant", "content": msg})
            return AgentResponse(answer=msg, status="error", confidence=0.4,
                                 caveats=[f"{exc.kind} error"], action_taken=None)

        # Refresh context after a structural change (AGT-20).
        if spec and spec.domain in {"entities", "structure", "dimensions", "assignments", "hierarchy"}:
            self.context.invalidate()

        result_msg = {
            "role": "user",
            "content": (f"[SYSTEM] The confirmed action '{p.tool}' executed successfully. "
                        f"Raw API result: {json.dumps(rec.__dict__ if rec else {}, default=str)[:600]}. "
                        "Give the user the final structured summary: what was done, the new state "
                        "(id/code/name/key fields), and a suggested next step."),
        }
        self.session.messages.append(result_msg)
        try:
            narr = await self.llm.complete(self.session.messages, temperature=0.2)
            answer = narr.content
        except LLMError:
            answer = f"Done. '{p.tool}' completed successfully."
        self.session.messages.append({"role": "assistant", "content": answer})
        api_records = [ApiCallRecord(method=rec.method, url=rec.url, status=rec.status)] if rec else []
        return AgentResponse(
            answer=answer, action_taken=f"Executed {p.tool}", api_calls=api_records,
            status="ok", confidence=0.95,
        )

    # -----------------------------------------------------------------------
    async def _execute(self, name: str, args: dict[str, Any], spec, *, raise_on_error: bool = False):
        """Run a tool, record telemetry, and append a tool result to the loop."""
        try:
            data, call = await self.registry.dispatch(name, args)
        except ApiError as exc:
            self.audit.record(ToolEvent(name, dict(args), exc.status, 0, False))
            if raise_on_error:
                raise
            friendly = self.harness.explain_error(exc)
            self._tool_result_for_name(name, {"error": friendly, "kind": exc.kind})
            return None, None
        self.audit.record(ToolEvent(name, dict(args), call.status, call.duration_ms, call.ok))
        self._tool_result_for_name(name, self._truncate_result(data))
        source = f"{call.method} {call.url}" if spec and spec.method == "GET" else None
        return ApiCallRecord(method=call.method, url=call.url, status=call.status), source

    def _dependents(self, spec, args):  # placeholder hook for dependency lookup (AGT-07)
        async def _noop():
            return []
        return _noop()

    # -- message helpers -----------------------------------------------------
    def _assistant_tool_msg(self, resp) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": resp.content or None,
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}}
                for tc in resp.tool_calls
            ],
        }

    def _tool_result(self, tool_call_id: str, payload: Any) -> None:
        self.session.messages.append(
            {"role": "tool", "tool_call_id": tool_call_id, "content": json.dumps(payload, default=str)})

    def _tool_result_for_name(self, name: str, payload: Any) -> None:
        # attach to the most recent assistant tool_call with this name
        for msg in reversed(self.session.messages):
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                for tc in msg["tool_calls"]:
                    if tc["function"]["name"] == name and not self._answered(tc["id"]):
                        self._tool_result(tc["id"], payload)
                        return
        # fallback: standalone tool message (shouldn't normally happen)
        self._tool_result("auto", payload)

    def _answered(self, tool_call_id: str) -> bool:
        return any(m.get("role") == "tool" and m.get("tool_call_id") == tool_call_id
                   for m in self.session.messages)

    def _truncate_result(self, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data = dict(data)
            data["items"] = data["items"][: settings.list_truncate]
        return data

    def _finalize(self, content: str, api_records, sources, acted: bool) -> AgentResponse:
        caveats = []
        if self.registry.client.using_mock:
            caveats.append("Operating against the offline mock ERP backend (simulated data).")
        self.harness.jitter.reset()
        return AgentResponse(
            answer=content or "(no answer)",
            action_taken="Completed one or more write operations." if acted else None,
            api_calls=api_records,
            sources_used=list(dict.fromkeys(sources)),
            confidence=0.9 if content else 0.4,
            caveats=caveats,
            status="ok",
        )
