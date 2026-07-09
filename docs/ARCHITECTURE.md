# Nexus AI Agent — Architecture & Design Rationale

This document explains *why* the system is shaped the way it is. It maps the client's
four requested components (Agent, MCP, Workflow, Harness) onto the implementation and
records the key design decisions.

## Design principle: the harness is the center of gravity

The reliability of an LLM agent in production depends heavily on the *harness* — the
engineering substrate around the model (execution/transport, tool interface, context
management, orchestration, observability, verification, governance) — not the model alone.
So the harness is the top-level object here and everything else plugs into it.

| Concern | Our implementation |
|---|---|
| **Execution / transport** | Async HTTP client with retry/backoff; in-memory mock sandbox as a backup. |
| **Tool interface** | `mcp/` — every endpoint as a `ToolSpec`; JSON-Schema tool generation; dynamic, discoverable tool listing. |
| **Context management** | `memory/context.py` — cached enterprise context as the fast "hot" tier; budget truncation via `fast`. |
| **Lifecycle / orchestration** | `agent/agent.py` loop + `workflow/` playbooks (cyclic, stateful, confirmation-gated). |
| **Observability** | `observability/audit.py` — redacted, per-call tool telemetry. |
| **Verification** | Confirmation gates + clarifier + deterministic guardrails before mutations. |
| **Governance** | Rate-limiting, JWT redaction, tenant isolation, RBAC, read-only preset, destructive warnings. |

## Layer 1 — Agent

A **cyclic** tool-calling loop: the model proposes tool calls, the harness mediates each,
results feed back, and it repeats until a final answer or a gate halts the turn. (Cycles —
not a fixed pipeline — are what let it retry and self-correct.) Prompts are composed from a
fixed core contract + a preset overlay + a customizable per-deployment slot + the acting
user's access scope + live enterprise context, kept under the 10k-token budget.

**Confirmation is stateful across turns.** When the model requests a mutation, the agent
does *not* execute it — it records a `PendingConfirm`, answers the tool call with a
"pending" sentinel (keeping the tool-call transcript valid), and returns a structured
confirmation. The next user turn ("yes"/"no") resolves it; on "yes" the action executes
deterministically and the model narrates the result. This satisfies AGT-06/08 ("never
delete in the mention turn") robustly, without dangling tool-call ids.

## Layer 2 — MCP

The tool layer follows the Model Context Protocol shape: decoupled, discoverable, granularly
permissioned. We don't run a wire-level MCP server here (single-process prototype), but we
adopt its *shape*: one declarative tool table (`endpoints.py`) is the single source of truth
from which both the LLM tool schemas and the concrete HTTP requests derive. Adding future
modules/endpoints = adding rows to that table (or a plugin YAML file). Granular permissioning
shows up as RBAC scoping and the `read_only` preset (disallowed/mutating tools are simply
never exposed) plus per-module scoping to keep prompts lean.

**Entity resolution** (AGT-01/02) uses the `fast` fuzzy matcher over cached lists: an exact
code/slug wins immediately; otherwise ranked matches, with ambiguity surfaced to the user
rather than guessed.

## Layer 3 — Workflow

Reusable playbooks for recurring, multi-step scenarios (SOPs). Workflows are declarative
`Workflow(steps=…)` objects matched against the user's utterance and injected as
authoritative guidance, so the model follows the correct sequence and grouping (e.g., a
reorg is *always* close-then-create, preserving history — AGT-15). In effect the playbook
is a high-level specification compiled into behaviour. User-authored **skills** (from
`config/skills/`) are loaded as additional workflows.

## Layer 4 — Harness

The substrate. **Presets** are named behaviour profiles (`enterprise_safe`, `autonomous`,
`read_only`, `fast_batch`) that re-tune the whole system without touching agent code.
**Actions** are the deterministic, model-independent behaviours applied around every turn:

- **Intent identification** — a cheap keyword classifier that runs *before* spending a
  model call, driving tool-scoping and gating.
- **Clarification** — targeted questions for missing required fields (AGT-03).
- **Jittering / loop-breaking** — detect repeated identical tool calls and inject a
  corrective hint instead of spinning, plus full-jitter retry backoff.
- **Confirmation gate**, **rate-limiter**, **error translation** (§1.7 → plain language).
- **RBAC** — the acting user's roles resolve to a read/write module grant that scopes the
  exposed tools (`access/`).

## Context management (hot tier)

Full multi-tier memory is unnecessary for a single-session ERP operator, so we implement the
"hot tier" that matters here: a pre-warmed enterprise context cache (AGT-19) that answers
meta questions locally and grounds the model, invalidated after structural mutations
(AGT-20). Deeper recall/archival persistence is a documented future extension.

## Why Cython here (and only here)

Most of this system is I/O-bound (network to the ERP and the LLM), where a native extension
buys nothing. We applied Cython to the two genuinely CPU-bound inner loops that run
frequently and scale with org size — fuzzy entity matching and token budgeting — and nowhere
else. Both ship with exact pure-Python fallbacks, so correctness never depends on the native
build.

## Extensibility

New departments/systems are added without code: a YAML file in `config/integrations/`
declares a service + its tools (its own base URL/auth, becoming a new module), and a YAML
file in `config/skills/` declares a playbook. The loader validates them defensively (a bad
file is skipped and reported, never crashes the agent). External integrations execute through
a generic HTTP client; core ERP tools keep the full JWT lifecycle.

## Provider choice: DeepSeek

The client spec names Claude; this build uses DeepSeek per client direction. The `llm/` layer
is a thin, provider-agnostic adapter over an OpenAI-compatible chat-completions API with tool
calling, so switching providers — or running a hybrid cheap-router / capable-reasoner setup
for cost savings — is a contained change.

## Known future work

See [`GAP_ANALYSIS.md`](GAP_ANALYSIS.md) for the full assessment. Headline items: durable
state/checkpointing and shared session persistence; tiered recall/archival memory; a
deterministic risk-policy gate and an independent audit watchdog for finance mutations; a
trajectory-level evaluation harness over the audit logs; and wire-level protocol interop.
