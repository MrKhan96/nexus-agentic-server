# Nexus AI Agent — Capability Gaps & Roadmap

**What this is:** an honest engineering audit of what the current system does, what a
hardened production deployment still needs, and in what order to build it. Each gap notes
the target capability, our current state, what's missing, and a rough effort/priority.

**TL;DR.** We have a solid, safe, *single-agent* harness: a discoverable tool interface,
governance gates, a context cache, audit logging, RBAC, a plugin system, and a concurrent
multi-user API. The biggest remaining gaps are **persistent/tiered memory**,
**behavioural (trajectory) evaluation**, **durable state (checkpointing)**, **multi-agent
orchestration**, and **wire-level protocol interoperability**.

---

## 1. Scorecard

| Capability | Target (industry-standard) | Our status | Gap |
|---|---|---|---|
| Tool interface | Decoupled, discoverable tools | ✅ Data-driven registry, JSON-Schema, 131+ tools, module-scoped | ⚠️ In-process only; no wire-level server, no read-only "resources"/prompt primitives |
| Governance | Hard gates, PII masking, whitelists | ✅ Confirm-before-mutate, destructive warnings, rate-limit, JWT redaction, tenant isolation, RBAC, read-only preset | ⚠️ No PII/redaction filter on inputs; no deterministic risk-limit gate |
| Context management | Tiered memory, self-editing | 🟡 Hot-tier cache only (enterprise context) | ❌ No recall/archival tier, no persistence, no summarization/belief-revision |
| Orchestration | Cyclic, checkpointed state | 🟡 Cyclic tool loop + confirmation state | ❌ No checkpointer / rollback / crash recovery |
| Multi-agent | Manager + specialist delegation | ❌ Single agent only | ❌ No sub-agents, no manager/worker, no peer delegation |
| Observability | Span/trajectory tracing | 🟡 Redacted tool-call audit log | ❌ No trajectory metrics, no trace spans, no distributed tracing |
| Evaluation | Behavioural + cost metrics | ❌ Unit/smoke tests only | ❌ No behavioural eval harness, no cost-per-task metric, no eval sets |
| Independent auditor | Watchdog + kill switch | ❌ None | ❌ No second, independent monitor |
| Audit durability | Tamper-evident trail | 🟡 Append-only JSONL audit | ❌ Not hash-chained/immutable; memory not versioned |
| Model strategy | Cheap router + capable reasoner | 🟡 Single model + unused fallback field | ❌ No routing/tiering logic wired |
| Interoperability | Cross-system agent delegation | ❌ None | ❌ No wire-level protocol server, no capability card, no repo permissions file |
| Concurrency / multi-user | Many users, isolated state | ✅ Session manager, per-session JWT, non-blocking confirm | ⚠️ In-memory only; not horizontally scalable/persistent |

Legend: ✅ done · 🟡 partial · ⚠️ minor gap · ❌ missing

---

## 2. Detailed gaps

### 2.1 Tiered / persistent memory — **highest-value gap**
**Target:** memory beyond a single context window — a fast in-context working set, a
searchable store of past interactions, and a long-term knowledge store — with the agent
able to summarise and self-correct its own stored facts.

**We have:** a single **hot tier** — `memory/context.py` pre-warms and caches enterprise
context, invalidated on structural mutations. That's it. Conversations live only in
process memory and are lost on restart.

**Missing:**
- **Recall tier** (vector store of past interactions) so the agent remembers prior sessions.
- **Archival tier** (semantic store for docs/SOPs/learned facts).
- **Autonomous compression** when the message buffer fills (we currently just grow the
  list; long chats will eventually exceed the token budget).
- **Self-editing / fact correction** (e.g., learn a user's default currency and persist it).
- A post-action "reflection" step to update state before replying.

**Effort:** M–L. Start with a summarization step + a pluggable `MemoryStore` interface
(SQLite/pgvector), then working-memory blocks.

### 2.2 Behavioural (trajectory) evaluation — **highest-value gap**
**Target:** "pass/fail" on the final answer is insufficient; measure the *path* —
tool-selection accuracy, step efficiency, error-recovery rate, and answer faithfulness —
plus cost per successful task.

**We have:** offline unit/smoke tests (endpoint table, actions, mock transport, a stubbed
full turn). No behavioural evaluation of real runs.

**Missing:**
- A **trajectory evaluator** over the audit log (tool-selection accuracy, steps-vs-optimal,
  recovery rate).
- **Cost-per-successful-task tracking** — we capture token usage from the model responses
  but don't aggregate it.
- A private, held-out **eval set** of gold prompt → expected-tool-sequence cases.
- **Model-as-judge** faithfulness checks on answers.

**Effort:** M. We already log every tool call; an `evaluation/` module can consume it.

### 2.3 Durable state & checkpointing — **high**
**Target:** persist agent/session state per step so runs survive restarts, support
human-in-the-loop pauses, and can be rewound/replayed for debugging.

**We have:** confirmation state survives *within* a running process; the `SessionManager`
holds sessions in memory. A crash or redeploy loses every conversation and pending action.

**Missing:**
- A **checkpointer** (Postgres/Redis/SQLite) persisting session state per turn.
- **Crash recovery** — resume a pending confirmation after restart.
- **Rollback / replay** for debugging non-deterministic runs.

**Effort:** M. The `SessionRuntime` is already the natural serialization boundary.

### 2.4 Multi-agent orchestration — **medium**
**Target:** complex tasks handled by a planner/manager that decomposes work and delegates
to specialist sub-agents, with guardrails against drift and runaway loops.

**We have:** one agent with a workflow-playbook overlay. Good for the current CRUD-style
scope; insufficient for cross-module orchestration ("close the quarter": finance + HR + PM).

**Missing:** a **planner/manager** agent that spawns scoped sub-agents per module and merges
results; guardrails against intent drift across handoffs and multi-agent loop cascades (we
have single-agent loop-breaking today, but nothing for multi-agent).

**Effort:** L.

### 2.5 Independent auditor + deterministic risk gate — **high for finance**
**Target:** an independent monitor that can halt the system on policy deviation, plus a
deterministic (non-LLM) rule engine that blocks actions breaching hard limits regardless of
model confidence.

**We have:** deterministic confirmation/clarify/rate-limit gates and destructive warnings.
No independent watchdog; no hard business-rule engine beyond what the backend enforces.

**Missing:**
- An **independent watchdog** streaming the audit log, tripping a kill switch on SOP
  deviation.
- A **policy/risk engine** (deterministic Python) for limits like "no cost-center budget
  change > X without dual approval," "no bulk deactivation," etc.

**Effort:** M. Slots cleanly beside `ConfirmationGate` as a pre-execution hard gate.

### 2.6 Wire-level interoperability — **medium**
**Target:** expose the tools over a real protocol so other hosts/agents can use them, and
consume/delegate to peer agents; declare machine-readable permissions.

**We have:** an in-process registry with dynamic tool discovery and granular read-only
scoping, but nothing on the wire.

**Missing:** a real protocol server exposing our tools to other hosts; read-only "resource"
and prompt primitives; a peer/capability card for agent-to-agent delegation; a
machine-readable repo permissions file; and transport-level auth hardening (signed
manifests, scoped tokens).

**Effort:** M (server) / L (peer delegation).

### 2.7 Observability depth — **medium**
**Target:** span-level tracing with latency-per-step, tokens-per-path, and step-level human
feedback.

**We have:** a redacted JSONL audit log + in-memory tail + per-call duration/status.

**Missing:** distributed **tracing spans**, correlation-id propagation from API headers
(the spec asked for this), a trace viewer, and step-level thumbs-up/down capture for tuning.

**Effort:** S–M.

### 2.8 Model tiering & cost control — **medium**
**Target:** route cheap/simple work (reads, intent) to a small model and reserve the strong
model for planning; track cost per successful task.

**We have:** a single model with a `fallback_model` config field (not actively used).

**Missing:** the routing logic; wiring the fallback on error/high-load; aggregating cost per
successful task.

**Effort:** S–M (our LLM layer is already provider-agnostic).

### 2.9 Tamper-evident audit — **low–medium (compliance)**
**Target:** an audit trail that can't be silently altered (hash-chained / write-once).

**We have:** append-only JSONL with secret redaction.

**Missing:** hash-chaining (each entry includes the prior entry's hash) for tamper evidence;
an optional write-once/object-storage sink. Cheap to add and high signal for finance.

**Effort:** S.

### 2.10 Horizontal scale & session persistence — **medium (ops)**
**We have:** an in-process `SessionManager` (great for a single node; TTL eviction, caps).

**Missing:** a shared session/state backend (Redis) so sessions survive restarts and span
multiple server replicas behind a load balancer; distributed rate-limiting.

**Effort:** M. (Overlaps 2.3.)

---

## 3. Prioritized roadmap

**Now (before/around demo):** none required — the current system is demo-complete. If time
allows, add **cost-per-task aggregation** and **hash-chained audit** (both small, high-signal).

**Next (post-demo hardening):**
1. **Durable checkpointing + session persistence** (2.3 / 2.10) — turns the prototype into
   something that survives restarts and scales.
2. **Behavioural evaluation + cost metrics** (2.2) — you can't improve what you don't
   measure; we already emit the raw tool-call telemetry.
3. **Deterministic risk/policy engine + independent auditor** (2.5) — essential once real
   finance mutations are live.
4. **Tiered memory** (2.1) — recall + summarization for long / repeat conversations.

**Later (platform):**
5. Multi-agent manager/worker orchestration (2.4).
6. Wire-level protocol server + peer delegation + repo permissions file (2.6).
7. Distributed tracing + model tiering/routing (2.7 / 2.8).

---

## 4. What we deliberately did *not* build (and why that's fine)

- **Decentralized / on-chain agent infrastructure and crypto payment rails.** Irrelevant to
  an internal enterprise ERP agent. Skip unless the product pivots.
- **A full external memory/agent-OS platform.** Overkill for single-tenant CRUD today; the
  tiered design in 2.1 is the pragmatic subset.
- **Browser / computer-use agents.** Out of scope — everything here is API-mediated.
