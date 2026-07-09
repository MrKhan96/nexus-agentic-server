# Nexus AI Agent

An **agentic harness** that lets a user run every operation across the **Nexus Enterprise
Suite** through natural language — organisation & finance, administration, **HR, project
management, and sales/CRM**. It is the developer implementation of the client's *Enterprise
Agent & API Requirements Specification v1.0* (`enterprise-agent-api-requirements.pdf`),
extended into a multi-domain, multi-user platform.

**131+ tools across 6 built-in modules** (core · admin · org · hr · pm · sales), reachable
via an interactive CLI **or a concurrent multi-user text API**. Each user's agent is
**role-aware** (RBAC), and anyone can **extend it with their own skills and integrations**
(new departments) via plain YAML — no code. See [`docs/GAP_ANALYSIS.md`](docs/GAP_ANALYSIS.md)
for a candid audit of what's built and what's still on the roadmap.

### Role-aware agents (RBAC)
Every user carries roles (from their JWT, or passed per request). The agent resolves those
into an **access grant** — which modules they may *read* vs *change* — and only exposes the
permitted tools, telling the user its scope in-prompt. `HR.Manager` gets HR writes; a
`Sales.Viewer` can read sales but not mutate anything, and org tools never appear for them.
Rules are heuristic by default and overridable in [`config/roles.yaml`](config/roles.yaml).

### User-extensible: skills + integrations (no code)
Drop YAML into `config/` to add capabilities without touching Python — this is how new
departments are onboarded:
- **`config/integrations/*.yaml`** — a new service + its tools (a new module). Example:
  [`helpdesk.yaml`](config/integrations/helpdesk.yaml) adds an IT ticketing module.
- **`config/skills/*.yaml`** — reusable playbooks that chain tools across modules. Example:
  [`employee_onboarding.yaml`](config/skills/employee_onboarding.yaml) spans HR + Helpdesk + PM.

Full guide: [`config/README.md`](config/README.md). Inspect what's loaded at `GET /v1/plugins`.

> **New here?** Start with [`docs/CLIENT_HANDOVER.md`](docs/CLIENT_HANDOVER.md) — a
> stakeholder-facing overview of what the system is, how it works, and why it's built this way.

> **Guiding rule from the spec:** *Every API = one prompt.* There is no API-only
> capability — anything the REST API can do, the agent can do from a conversational
> instruction, with intent resolution, confirmation-before-mutation, clarification of
> ambiguity, and full explainability.

---

## 1. What this is

A prototype, production-shaped Python system with four cleanly separated layers, built
to connect to the **existing** Nexus Finance ERP REST API (the demo tenant in the spec).
An in-memory **mock backend** is included as an offline backup for demos and tests.

```
┌────────────────────────────────────────────────────────────────────┐
│                        HARNESS  (the substrate)                     │
│  presets · intent-ID · clarify · jitter/loop-break · confirmation   │
│  gate · rate-limit · error translation · audit · context cache      │
│                                                                     │
│   ┌───────────────┐   ┌──────────────┐   ┌───────────────────────┐  │
│   │  AGENT layer  │   │ WORKFLOW     │   │      MCP layer        │  │
│   │  reasoning    │──▶│ layer        │──▶│  ~98 tools = ERP      │  │
│   │  loop +       │   │ domain       │   │  endpoints (1:1),     │  │
│   │  prompts      │   │ playbooks    │   │  transport + auth     │  │
│   └───────┬───────┘   └──────────────┘   └───────────┬───────────┘  │
│           │                                          │              │
│      DeepSeek LLM                          Nexus Finance ERP API    │
└────────────────────────────────────────────────────────────────────┘
```

### The four layers (as requested)

| # | Layer | Package | Responsibility |
|---|-------|---------|----------------|
| 1 | **Agent** | `nexus_agent.agent` | The DeepSeek tool-calling reasoning loop; system + customizable prompts; the mandatory response schema (§1.6). |
| 2 | **MCP** | `nexus_agent.mcp` | Every ERP endpoint declared once as a `ToolSpec`; JSON-Schema tool generation; transport with JWT lifecycle; entity name→UUID resolution; error taxonomy; mock backend. |
| 3 | **Workflow** | `nexus_agent.workflow` | Domain playbooks / SOPs (reorg, legal-entity stand-up, tenant onboarding) injected as authoritative guidance when a scenario is detected. |
| 4 | **Harness** | `nexus_agent.harness` | The environment the agent "lives in": named **presets**, and the **actions** — intent identification, clarification, **jittering / loop-breaking**, confirmation gates, rate-limiting, error translation. |

Supporting layers: `nexus_agent.access` (RBAC role→access policy),
`nexus_agent.plugins` (user-added skills + integrations loader),
`nexus_agent.server` (concurrent multi-user text API),
`nexus_agent.memory` (enterprise context cache),
`nexus_agent.observability` (redacted audit trail + tool telemetry),
`nexus_agent.fast` (Cython acceleration with pure-Python fallback),
`nexus_agent.llm` (provider-agnostic DeepSeek client).

---

## 2. Quick start (conda)

```bash
# 1. create the environment (Python 3.12 + deps + Cython)
conda env create -f environment.yml
conda activate nexus-agent

# 2. configure secrets
cp .env.example .env
#   → set NEXUS_DEEPSEEK_API_KEY, and confirm the NEXUS_ERP_* values

# 3. (optional) compile the Cython hot paths — see §6. Skips gracefully if it can't.
python setup.py build_ext --inplace

# 4a. run the interactive CLI demo
python -m cli.chat
#   or:  python -m cli.chat --preset autonomous --mode auto

# 4b. OR run the multi-user text API (concurrent sessions)
python -m nexus_agent.server        # serves on :8080  (uvicorn)
```

### Text API (multi-user)

The agent is reachable over HTTP so many users can talk to it at once. Each request names a
`session_id`; the server routes it to that user's isolated conversation, processes one turn,
and returns the structured response. **A user sitting at a confirmation prompt blocks no one
else** — other users keep being served concurrently.

```bash
# start a conversation (session_id is minted if omitted)
curl -s localhost:8080/v1/chat -H 'content-type: application/json' \
  -d '{"message":"create a division called Operations with code OPS","session_id":"u42"}'
# -> {"status":"needs_confirmation","awaiting_confirmation":true, ...}

# the same user confirms later; meanwhile other session_ids run in parallel
curl -s localhost:8080/v1/chat -H 'content-type: application/json' \
  -d '{"message":"yes","session_id":"u42"}'
# -> {"status":"ok","action_taken":"Executed create_division", ...}
```

Endpoints: `POST /v1/chat` · `GET /v1/sessions/{id}` · `POST /v1/sessions/{id}/reset` ·
`DELETE /v1/sessions/{id}` · `GET /v1/modules` · `GET /health`.
Optional per-request fields: `user_id`, `auth_token` (per-user ERP JWT, AUTH-05),
`tenant_id`, `preset`.

Without a DeepSeek key the deterministic core still runs (mock ERP, tools, harness
actions) and `pytest` passes; the reasoning turn will report a clear "key not
configured" error.

### CLI slash commands
`/preset <name>` · `/tools` · `/context` · `/audit` · `/reset` · `/help` · `/quit`

---

## 3. Configuration

All settings are `NEXUS_`-prefixed env vars (see `.env.example`). Key ones:

| Variable | Meaning |
|----------|---------|
| `NEXUS_DEEPSEEK_API_KEY` | DeepSeek API key (required for reasoning). |
| `NEXUS_LLM_MODEL` | `deepseek-chat` (V3, tool-calling) or `deepseek-reasoner` (R1). |
| `NEXUS_ERP_BASE_URL` | ERP base URL (default: the spec's demo API). |
| `NEXUS_ERP_EMAIL/PASSWORD/TENANT_SLUG` | Service-account creds the agent logs in with (AUTH-01). |
| `NEXUS_ERP_MODE` | `live` (real API only), `mock` (offline), `auto` (live, fall back to mock). |
| `NEXUS_HARNESS_PRESET` | `enterprise_safe` · `autonomous` · `read_only` · `fast_batch`. |
| `NEXUS_ENABLED_MODULES` | `all`, or a subset like `core,admin,org` (e.g. run only org/finance against the live API). |
| `NEXUS_MAX_MESSAGES_PER_HOUR` | Rate limit (default 100, per NFR Security). |
| `NEXUS_CONTEXT_TOKEN_BUDGET` / `NEXUS_LIST_TRUNCATE` | Context budgeting (10k / 50 items). |
| `NEXUS_SERVER_PORT` / `NEXUS_SESSION_TTL_SECONDS` / `NEXUS_MAX_SESSIONS` | API server + session pool. |

---

## 4. How the client's requirements map to code

| Requirement (PDF) | Where it lives |
|---|---|
| Every API = one prompt (§1.1) | `mcp/endpoints.py` — ~98 `ToolSpec`s covering every documented endpoint. |
| Auth lifecycle: login, refresh 5 min early, 401 re-auth+retry, never leak JWT (AUTH-01..05) | `mcp/erp_client.py`, `observability/audit.py` (redaction). |
| Per-user, role-scoped sessions (AUTH-05) | `access/policy.py` RBAC grant + `server/sessions.py` (per-session JWT). |
| Intent-first, resolve names→UUIDs (AGT-01/02) | `agent/prompts.py`, `mcp/registry.py::resolve_entity` + `fast` fuzzy matcher. |
| Clarify missing/ambiguous (AGT-03) | `harness/actions.py::Clarifier`. |
| Natural-language dates, infer defaults (AGT-04/05) | Instructed in the system prompt; `dateutil` available. |
| Confirm before mutation; never delete in mention turn (AGT-06/07/08) | `harness/actions.py::ConfirmationGate` + stateful `agent/agent.py` pending flow. |
| Reorg = close + create, preserve history (AGT-15) | `workflow/domains.py::REORG`. |
| Multi-step workflows + partial-failure reporting (AGT-23/24/25) | `workflow/` playbooks + agent loop. |
| Enterprise context cache + invalidation (AGT-19/20/21) | `memory/context.py`. |
| Mandatory response schema (§1.6) | `agent/schema.py::AgentResponse`. |
| Error mapping 400/401/403/404/409/422/500/network (§1.7) | `mcp/errors.py` + `harness/harness.py::explain_error`. |
| Observability: redacted tool-call logs (§NFR) | `observability/audit.py`. |
| Token budget 10k / truncate lists at 50 (§NFR) | `fast` token budgeter + `agent/agent.py::_truncate_result`. |

---

## 5. ⚠️ Deviations from the spec (read this)

1. **Model provider.** The spec names `claude-sonnet-4` as primary. Per the client's
   direction for this build, the agent uses **DeepSeek** (`deepseek-chat`) via an
   OpenAI-compatible client. The LLM layer (`nexus_agent/llm`) is provider-agnostic —
   swapping back to Claude/other is a one-file change. See `docs/ARCHITECTURE.md`.
2. **Multi-domain scaffolds.** The client confirmed this is a full enterprise suite (HR,
   PM, Sales, …), not finance-only. Org/Finance/Admin tools map to the documented API.
   **HR, PM, and Sales** tools are included as clean, module-scoped scaffolds — they work
   against the mock backend today and are ready to point at each module's real routes as
   those APIs ship. Toggle them with `NEXUS_ENABLED_MODULES`. Reporting/AuditLog/Notifications
   from the spec remain to be added (one row each in `endpoints.py`).
3. **Cython native build** requires a C toolchain **including the Windows SDK**. If it's
   absent the system automatically uses the pure-Python fallback (identical behaviour,
   slower hot paths). Nothing else is affected.

---

## 6. Cython acceleration

Two genuinely CPU-bound hot paths are implemented in Cython with pure-Python fallbacks:

- `fast/_fastmatch.pyx` — Levenshtein/token fuzzy matcher for **entity name→record
  resolution** across the cached org tree (runs on many mutating prompts).
- `fast/_tokens.pyx` — approximate **token counting + budget truncation**, run on every
  turn to keep context within the 10k-token budget.

```bash
python setup.py build_ext --inplace     # compile; degrades gracefully if unavailable
```

`nexus_agent.fast.ACCELERATED` reports whether the native path is active (also shown in
the CLI banner). **Windows note:** you need the "Desktop development with C++" workload
*and* a Windows 10/11 SDK installed for the compile to find `io.h`; otherwise the
fallback is used.

---

## 7. Tests

```bash
pytest -q
```

14 offline tests (no network, no key) cover: the endpoint table, the fast layer, all
harness actions, the mock transport round-trip (incl. 409 conflict), a **full agent turn
driven by a stub LLM** (read → confirmation-gated create), **concurrent multi-user
sessions** (isolation + non-blocking confirmation), **plugin loading + dispatch**, and
**RBAC tool-scoping** per role.

---

## 8. Project layout

```
Nexus AI Agent/
├─ README.md                     ← you are here
├─ environment.yml · requirements.txt · pyproject.toml · setup.py · .env.example
├─ cli/chat.py                   ← interactive demo REPL
├─ config/                       ← USER PLUGINS: integrations/ · skills/ · roles.yaml
├─ docs/ARCHITECTURE.md          ← design deep-dive + rationale
├─ docs/GAP_ANALYSIS.md          ← what's built and what's still on the roadmap
├─ tests/  (test_smoke.py · test_server.py · test_plugins_rbac.py)
└─ src/nexus_agent/
   ├─ config.py
   ├─ llm/           (DeepSeek client — provider-agnostic)
   ├─ agent/         (Layer 1: loop, prompts, response schema)
   ├─ mcp/           (Layer 2: endpoints, spec, transport, registry, errors, mock, http_integration)
   ├─ workflow/      (Layer 3: engine + domain playbooks)
   ├─ harness/       (Layer 4: presets + actions + orchestrator)
   ├─ access/        (RBAC: role → module read/write grant)
   ├─ plugins/       (user-added skills + integrations: models, loader, builder)
   ├─ server/        (concurrent multi-user text API: sessions + FastAPI app)
   ├─ memory/        (enterprise context cache)
   ├─ observability/ (audit + telemetry)
   └─ fast/          (Cython hot paths + pure-Python fallback)
```

---

## 9. Demo script (suggested flow for the 2-day demo)

1. `python -m cli.chat` → show the banner (model, tools count, preset, backend).
2. **Read:** "List all business units" / "How many branches do we have?"
3. **Create w/ confirmation:** "Create a division called Operations with code OPS" →
   agent shows the structured confirmation → "yes".
4. **Clarify:** "Create a legal entity called Nexus UK" → agent asks for the missing
   `slug`, `country`, `currency`.
5. **Destructive warning:** "Delete branch LON" → irreversibility warning, no delete in
   the same turn.
6. **Workflow:** "Move business unit EMEA-OPS from division CONS to division EMEA-DIV" →
   reorg playbook (close + create).
7. `/preset read_only` → show mutating tools disappear; `/audit` → show telemetry.

See `docs/ARCHITECTURE.md` for the full design rationale and `docs/GAP_ANALYSIS.md` for the
capability assessment and roadmap.
