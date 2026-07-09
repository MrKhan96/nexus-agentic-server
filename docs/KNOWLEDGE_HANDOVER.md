# Nexus AI Agent — Solution Overview & Knowledge Handover

**Audience:** Nexus stakeholders (product, engineering, operations).
**Purpose:** explain what the system is, how it works, why it is engineered the way it is,
and how to operate and extend it.
**Status:** working prototype, demo-ready, built to grow into production.

---

## 1. Executive summary

The Nexus AI Agent is a **natural-language control plane** for the Nexus Enterprise Suite.
It lets any authorized user run enterprise operations — across Organisation & Finance,
Administration, HR, Project Management, and Sales/CRM — simply by describing what they want,
in plain language. Every capability the underlying APIs expose is reachable through
conversation; there is no operation that requires touching the API directly.

Critically, it is not a thin "chat wrapper." It is a governed **agent platform** built on a
disciplined engineering foundation: it resolves user intent, confirms before it changes
anything, asks for missing details instead of guessing, respects each user's permissions,
explains everything it does, and can be extended to new departments without writing code.

**In one line:** it turns the entire ERP into something you can operate by talking to it —
safely, transparently, and within each user's authority.

---

## 2. The opportunity

Enterprise systems are powerful but hard to use. Their value is gated behind forms, field
names, IDs, permissions, and multi-step procedures that only trained specialists navigate
confidently. That friction slows every team and concentrates routine work on a few experts.

An agent that understands intent removes that friction:

- **Anyone can operate the system** — "create a division called Operations," "who does the
  EMEA business unit report to?", "onboard a new employee" — without learning the API.
- **Procedures become one instruction** — multi-step workflows (a reorg, a new-entity
  stand-up, an employee onboarding across HR/IT/Projects) run as a single guided request.
- **The system explains itself** — every action comes back with what was done, what changed,
  and what to do next.

The result is faster operations, fewer errors, and enterprise capability that scales to the
whole organisation instead of a handful of specialists.

---

## 3. Solution at a glance

| Dimension | What the system delivers |
|---|---|
| **Coverage** | 130+ operations across **6 business modules** (core, admin, org/finance, HR, PM, sales) — every documented API operation is a conversational capability. |
| **Interfaces** | An interactive console **and** a multi-user HTTP text API for embedding in any product. |
| **Safety** | Confirms before every change, warns on destructive actions, never deletes in the turn deletion is first mentioned, clarifies ambiguity instead of guessing. |
| **Trust** | Every response states what was done, which calls were made, its confidence, caveats, and a suggested next step. |
| **Security** | Per-user, role-scoped sessions; credentials/tokens never logged or exposed; strict tenant isolation. |
| **Personalisation** | **Role-aware** — each user's agent only offers what their role permits, and says so. |
| **Extensibility** | New departments/systems and reusable playbooks are added with plain configuration files — **no code**. |
| **Scale** | Serves **many users concurrently**, each with an isolated, private conversation. |
| **Reliability** | Provider-agnostic model layer; automatic offline fallback; comprehensive automated tests. |

---

## 4. Design philosophy (a research-informed foundation)

This system is built on a body of research into how modern AI agents succeed or fail in
production. That work shaped a set of engineering principles that run through every layer.
The client benefits from these principles directly; they are the difference between a demo
and a dependable system.

1. **Reliability comes from the environment around the model, not just the model.** The
   biggest lever on real-world dependability is the *engineering substrate* that wraps the
   model — how it is given tools, context, guardrails, and recovery behaviour. We invested
   accordingly: the substrate ("the harness") is the core of the architecture, and the model
   is a swappable component within it.

2. **Determinism where it matters.** Anything safety-critical — confirmation, permission
   checks, retries, rate limits, error handling — is handled by deterministic code, *not* by
   asking the model nicely. The model proposes; the harness disposes.

3. **Intent in, structure out.** Users express goals in natural language; the system converts
   them into precise, validated operations and returns a consistent, machine-readable result
   every time.

4. **Decoupled, discoverable tools.** Capabilities are declared as data and discovered at
   runtime, aligned with the direction of open tool-interface standards. Adding capability is
   adding a declaration, not rewiring the system.

5. **Grounded, not guessing.** The agent works from live, cached enterprise context and
   resolves names to records before acting — and asks when it isn't sure, rather than
   fabricating.

6. **Recover, don't spin.** The system detects when it is repeating itself or hitting
   transient failures and corrects course, instead of looping or failing hard.

7. **Everything is observable.** Every action is recorded (with secrets stripped) so behaviour
   can be audited, measured, and improved over time.

These principles are why the system behaves predictably under real conditions — and they are
the foundation the roadmap (Section 12) builds on.

---

## 5. Architecture

The system is organised into four primary layers plus supporting services. Each layer has a
single, clear responsibility, which keeps the system easy to reason about, test, and extend.

```
┌──────────────────────────────────────────────────────────────────────┐
│                     HARNESS  (the governed substrate)                  │
│   presets · intent detection · clarification · confirmation gates ·    │
│   loop-breaking · rate limiting · error translation · RBAC · audit     │
│                                                                        │
│   ┌───────────────┐   ┌───────────────┐   ┌────────────────────────┐   │
│   │  AGENT layer  │──▶│ WORKFLOW layer│──▶│      TOOL layer        │   │
│   │  reasoning +  │   │ domain        │   │  every API operation   │   │
│   │  prompts      │   │ playbooks     │   │  as a discoverable tool│   │
│   └───────┬───────┘   └───────────────┘   └───────────┬────────────┘   │
│           │                                           │                │
│      Language model                        Enterprise Suite APIs       │
└──────────────────────────────────────────────────────────────────────┘
     Supporting: access control (RBAC) · plugins · multi-user server ·
                 context cache · audit/observability · acceleration
```

### The four core layers

1. **Agent** — the reasoning loop. It interprets the user, decides which operations to
   perform, executes them through the tool layer, and composes a clear, structured answer.
   Its behaviour is governed at every step by the harness.

2. **Tool layer** — the catalogue of everything the agent can do. Every enterprise operation
   is declared once as a structured definition, from which both the model-facing description
   and the actual API call are generated. This single source of truth is what keeps 130+
   operations consistent and makes adding more trivial.

3. **Workflow layer** — reusable playbooks for recurring, multi-step procedures (e.g. a
   reorganisation, standing up a new legal entity, onboarding an employee). When a request
   matches a playbook, the agent follows the correct, safe sequence automatically.

4. **Harness** — the substrate the agent lives in. It provides the deterministic behaviours
   that make the agent trustworthy: intent detection, clarification, confirmation gates,
   loop-breaking, rate limiting, plain-language error handling, role-based scoping, and audit.
   Swappable **presets** re-tune the whole system's behaviour (e.g. a cautious enterprise
   profile vs. a read-only analyst profile) without changing code.

### Supporting services

- **Access control (RBAC)** — resolves each user's roles into what they may read vs. change.
- **Plugins** — loads user-authored capabilities and integrations from configuration.
- **Multi-user server** — the concurrent HTTP API and per-user session management.
- **Context cache** — pre-loads and maintains live enterprise context for grounding.
- **Audit / observability** — the redacted record of every action.
- **Acceleration** — native-speed handling of the few compute-heavy inner loops.

---

## 6. How a request flows (end-to-end)

1. **Authenticate & scope.** The user's session carries their identity and roles. The agent
   loads only the capabilities their role permits, and tells them the scope it's operating in.
2. **Understand.** The request is classified (what kind of operation, which domain) before any
   expensive processing, and matched against known playbooks.
3. **Ground & resolve.** The agent works from cached enterprise context and resolves any named
   entities ("branch LON") to concrete records. If a name is ambiguous, it lists the
   candidates and asks — it does not guess.
4. **Clarify if needed.** If a required detail is missing, it asks a specific, targeted
   question rather than rejecting the request or inventing a value.
5. **Confirm before changing.** For any create/update/delete/close, it presents a structured
   summary of exactly what it will do and waits for explicit approval. Destructive actions get
   an extra warning. Nothing is changed on the turn a deletion is first mentioned.
6. **Execute & explain.** On approval it performs the operation and returns a structured result:
   what was done, the new state, the calls made, its confidence, any caveats, and a suggested
   next step.
7. **Record.** The whole interaction is logged (with all secrets stripped) for audit.

Throughout, if the agent starts repeating itself or hits a transient error, the harness steps
in to correct or retry — so it recovers instead of spinning.

---

## 7. Safety, trust & governance

This is the system's defining strength. Safety is enforced by deterministic code, so it does
not depend on the model "choosing" to be careful.

- **Confirmation before every change** — with a clear, structured summary of the action.
- **Destructive-action protection** — irreversibility warnings; never acts on a deletion in
  the same turn it's first mentioned.
- **Clarify, don't guess** — targeted questions for missing or ambiguous input.
- **Full explainability** — every answer includes the action taken, the operations performed,
  confidence, caveats, and a next step.
- **Plain-language errors** — backend failures are translated into helpful guidance; raw
  technical errors, status codes, and stack traces are never shown to users.
- **Rate limiting** — protects the backend and controls cost per user.
- **Tenant isolation** — the agent always operates within the authenticated tenant and never
  accepts a tenant identity from user input.
- **Secret hygiene** — credentials and tokens never appear in logs, errors, or responses.

---

## 8. Role-based access (each user's agent reflects their role)

Every user carries roles. The system resolves those roles into a precise **access grant** —
which business modules they may *read* and which they may *change* — and then only exposes the
matching capabilities. The agent also states its scope up front, and if a user asks for
something beyond their permissions it explains that plainly and points them to an administrator.

Examples:
- An **HR manager** can read and change HR, but org/finance tools never appear for them.
- A **sales viewer** can look up customers and opportunities but cannot alter anything.
- An **administrator** has full reach.

Role rules work out of the box from standard role names and can be tailored per deployment
through a simple configuration file — no code.

---

## 9. Extensibility (add new departments without code)

The suite is designed to grow. Two kinds of plain configuration files, dropped into a folder,
extend the agent immediately:

- **Integrations** — declare a new service (a new department or external system) and the
  operations it exposes. Each becomes a new module of capabilities the agent can use, with its
  own address and authentication. This is how new departments come online.
- **Skills** — reusable playbooks that guide the agent through a scenario and can chain
  operations **across** modules (for example, an employee-onboarding skill that spans HR, IT
  ticketing, and Projects in one guided flow).

The loader is defensive: a malformed file is skipped and reported, never crashing the system.
This turns "add a new department" from an engineering project into a configuration task, and
lets non-developers safely tailor the agent to how each team actually works.

---

## 10. Multi-user & scale

The system is built for many users at once. Each user gets an **isolated, private
conversation** with its own identity, permissions, and context. Users are served
**concurrently**, and — importantly — a user who is pausing to approve an action **blocks no
one else**; everyone else continues to be served in parallel. Idle conversations are cleaned
up automatically. It embeds into any product through a simple text-in / structured-response
HTTP interface.

---

## 11. Engineering quality

- **Provider-agnostic model layer.** The language model is a swappable component; the current
  build uses a high-performance model, and switching providers is a contained change.
- **Automatic offline fallback.** If the live backend is unreachable, the system can fall back
  to a built-in simulator so demonstrations and development never stall.
- **Performance where it counts.** The handful of genuinely compute-heavy inner loops are
  implemented at native speed, with automatic pure-software fallbacks so nothing depends on a
  special build.
- **Comprehensive automated tests.** The core — capability catalogue, safety behaviours,
  multi-user concurrency and isolation, permission scoping, and extensibility — is covered by
  an automated test suite that runs offline in under a second.
- **Consistent, structured outputs.** Every response follows a fixed schema, making the system
  easy to integrate with dashboards, logs, and downstream automation.

---

## 12. Maturity & roadmap

The prototype is complete and demonstrable today. It is deliberately built so the natural next
steps are additive, not rewrites. The roadmap below reflects standard hardening for a
production agent platform.

**Near term (hardening):**
- **Durable state & session persistence** — so conversations and pending approvals survive
  restarts and scale across multiple servers.
- **Behavioural quality metrics** — measuring not just whether an answer was right, but whether
  the path was efficient and correct, plus cost-per-successful-task tracking. (The raw signals
  are already captured.)
- **Deterministic policy/risk gate & independent watchdog** — hard, non-bypassable business
  limits (e.g. approval thresholds) and an independent monitor with a system-wide stop — most
  valuable once real financial changes go live.

**Medium term (capability):**
- **Longer-term memory** — remembering prior sessions and accumulated knowledge for repeat and
  long-running conversations.
- **Coordinated multi-agent workflows** — a planner that delegates across modules for complex,
  cross-department objectives.

**Longer term (platform):**
- **Standardised interoperability** — exposing the toolset to other systems/agents over open
  protocols, and richer end-to-end tracing.

Each item slots cleanly into the existing architecture at a well-defined boundary.

---

## 13. Why this is a strong foundation

- **It is built on principles, not just features.** The safety, transparency, permissioning,
  and recovery behaviours come from a deliberate, research-informed engineering approach — the
  qualities that separate a dependable system from a demo.
- **It is safe by construction.** The guardrails are deterministic and cannot be talked around
  by the model.
- **It is honest.** Every action is explained and audited; the system tells users what it did,
  what it couldn't, and what to do next.
- **It respects your organisation.** Per-user permissions, tenant isolation, and strict secret
  hygiene are built in, not bolted on.
- **It grows with you.** New departments and procedures are added by configuration; the model
  is swappable; the roadmap is additive.
- **It is real.** It runs today, end to end, against live APIs, with automated tests and an
  offline fallback.

This is a solid, extensible base for an enterprise agent programme — engineered to be trusted
in production and to expand across the whole organisation.

---

## 14. Glossary

- **Agent** — the reasoning component that interprets requests and carries out operations.
- **Harness** — the governed substrate around the model providing safety, control, and recovery.
- **Tool / capability** — one enterprise operation the agent can perform.
- **Module** — a business area (org/finance, admin, HR, PM, sales, or a plugged-in department).
- **Preset** — a named behaviour profile that re-tunes the whole system.
- **Workflow / skill** — a reusable, guided multi-step procedure.
- **Integration** — a plugged-in service (department/system) added by configuration.
- **RBAC** — role-based access control: what a user may read vs. change.
- **Session** — one user's isolated, private conversation and state.
