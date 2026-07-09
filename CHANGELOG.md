# Changelog

A running log of changes made **on top of the original standalone Nexus AI Agent**,
so we can always trace — and revert — back to the original system.

> **Design note:** every integration change below is **additive and opt-in**. The core
> agent (built-in tools, harness, RBAC, plugin loader) is unchanged. The fastest way to
> return to the *original standalone behaviour* is in [§ Revert to original](#revert-to-original)
> — you do **not** need to undo the code edits, only remove one plugin file and leave the
> new env vars unset.

---

## [Unreleased] — 2026-07-09 — ERP + Frontend Integration

Goal: let the client's ERP frontend talk to this agent, and let this agent operate the
ERP's module APIs as safety-gated tools (through a bridge endpoint added to the ERP).

### Added
- **`config/integrations/nexus-erp.yaml`** *(new file)* — 11 specific, per-operation ERP
  tools (org / HR / sales) that route through the ERP's `agent-bridge` proxy. Writes are
  `mutation: true` (confirmed before running); reads are not. This is the only file that
  actually turns the ERP tools on.
- **Bridge transport** for plugin integrations (so a tool can keep its real ERP
  method/path while being proxied through one authenticated endpoint):
  - `src/nexus_agent/plugins/models.py` — `IntegrationDef` gained `transport`
    (`"direct"` | `"bridge"`), `bridge_path`, `tenant_id`, `tenant_env`.
  - `src/nexus_agent/mcp/http_integration.py` — added `_safe_json()` helper; `__init__`
    gained `bridge`, `bridge_path`, `tenant_id`; `_request()` gained a bridge branch that
    wraps the call as `POST {base}{bridge_path}` with `{method, path, query, body, tenantId}`
    and unwraps `{ok, status, data}`.
  - `src/nexus_agent/plugins/builder.py` — `import os`; `build_integration()` now passes
    `bridge=…`, `bridge_path=…`, `tenant_id=…` to the client.
- **CORS** so a browser frontend can call the API:
  - `src/nexus_agent/config.py` — added `cors_origins` setting + `cors_origin_list` property.
  - `src/nexus_agent/server/app.py` — imported `CORSMiddleware` and added
    `app.add_middleware(CORSMiddleware, …)`.

### New environment variables (all optional; unset = original behaviour)
| Var | Purpose |
|-----|---------|
| `NEXUS_ERP_BRIDGE_TOKEN` | Shared secret; must equal `AGENT_BRIDGE_TOKEN` on the ERP backend. |
| `NEXUS_ERP_TENANT_ID` | Tenant id/slug forwarded to the ERP as tenant context. |
| `NEXUS_CORS_ORIGINS` | Allowed browser origins (default `*`). |

### Behaviour when the above are **not** configured
- `config/integrations/nexus-erp.yaml` still loads, but its tools can't reach the ERP
  (no token/tenant) — in `mock`/`auto` mode they fall back to the in-memory mock; in
  `live` mode they error gracefully. The **built-in agent is unaffected either way.**

### <a id="revert-to-original"></a>Revert to the original standalone agent
Fastest (no code changes needed — the edits are inert without config/env):
1. Delete `config/integrations/nexus-erp.yaml`.
2. Leave `NEXUS_ERP_BRIDGE_TOKEN` / `NEXUS_ERP_TENANT_ID` unset (and set
   `NEXUS_ERP_MODE` back to your original value if you changed it).
3. Restart. The agent now exposes only its original built-in + other plugin tools.

Full code rollback (optional, if you also want the added code gone):
- Revert the edits in `config.py`, `server/app.py`, `plugins/models.py`,
  `mcp/http_integration.py`, `plugins/builder.py` (all are additive blocks marked in the
  "Added" list above), or via git: `git checkout <original-commit> -- <file>`.
- Nothing else references the bridge transport, so removing it is safe.

### Verification at time of change
- `pytest -q` → **14 passed**. Plugin bundle loads with **no errors**; `nexus-erp`
  registers in **bridge mode**; `erp_create_*` tools flagged mutation (confirmed).

### Companion changes in the ERP repo (`nexusai-erp-2`) — *not in this repo, listed for completeness*
- `artifacts/api-server/src/agent-bridge/agentBridge.ts` *(new)* + two mount lines in
  `artifacts/api-server/src/routes.ts` — the `/api/agent-bridge` endpoint this agent calls.
- `artifacts/nexusaifirst/src/components/NexusAgentChat.tsx` *(new)* + mount in
  `artifacts/nexusaifirst/src/main.tsx` — the frontend chat widget.
- To revert those: delete the two new files and remove their mount lines
  (`agent-bridge` router in `routes.ts`; `NexusAgentChat` in `main.tsx`).

---

## [Original] — baseline standalone agent
Four-layer agent (Agent / MCP tools / Workflow / Harness) over the Nexus Enterprise Suite:
131 built-in tools across 6 modules, RBAC, presets, user plugin system (skills +
integrations), concurrent multi-user text API, DeepSeek model layer, Cython hot paths with
pure-Python fallback. This is the state to which the entries above revert.
