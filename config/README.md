# Extending the Nexus Agent — Skills, Integrations & Roles

This directory is where **non-developers** (or any team adding a new department)
customise the agent **without writing Python**. Files here are loaded at startup;
malformed files are skipped and reported (they never crash the agent).

```
config/
├─ integrations/*.yaml   → new services + the tools they expose (a new "module")
├─ skills/*.yaml         → reusable capabilities / playbooks (behaviour)
└─ roles.yaml            → optional RBAC overrides (who can read/change which module)
```

Both YAML and JSON are supported. Point elsewhere with `NEXUS_PLUGINS_DIR`.

---

## 1. Add an integration (a new department / external system)

An **integration** declares a backend service and one tool per endpoint. See
[`integrations/helpdesk.yaml`](integrations/helpdesk.yaml) for a full example.

Minimum shape:

```yaml
name: helpdesk                       # unique id; also the module name
module: helpdesk                     # (optional) business module for RBAC/scoping
base_url: https://.../api/v1         # omit to route through the core ERP instead
auth: { type: bearer, token_env: NEXUS_HELPDESK_TOKEN }   # or { type: none }
tools:
  - name: create_ticket
    description: Open a new helpdesk ticket.   # the LLM reads this to choose the tool
    method: POST
    path: /tickets
    mutation: true                   # => the agent will confirm before calling it
    idempotent: false
    params:
      - {name: subject, in: body, type: string, required: true, description: ...}
```

- `mutation: true` → the confirmation gate applies automatically (AGT-06).
- `destructive: true` → adds the irreversibility warning (AGT-07).
- `in`: `path` | `query` | `body`. `{id}` in `path` is filled from the `id` param.
- If `base_url` is unreachable and `NEXUS_ERP_MODE=auto`, calls fall back to the
  mock backend so you can demo without the real service.

The new tools appear immediately (`GET /v1/plugins`, `/tools` in the CLI) and the
LLM can call them like any built-in tool.

## 2. Add a skill (a capability / playbook)

A **skill** shapes behaviour: when its `triggers` match the user's message, its
`instructions` are injected as authoritative guidance and its `steps` tell the
agent the correct order. See [`skills/employee_onboarding.yaml`](skills/employee_onboarding.yaml).

```yaml
name: employee-onboarding
triggers: [onboard a new employee, new hire]
instructions: |
  Follow this SOP and confirm each group before executing...
steps:
  - {tool: create_employee, description: Create the HR record, group: 1}
  - {tool: create_ticket,   description: Open an IT provisioning ticket, group: 2}
```

Skills can chain tools **across** modules/integrations (HR + Helpdesk + PM).

## 3. Roles (RBAC)

Each user's roles decide which modules their agent can **read** vs **change**.
`roles.yaml` (optional) maps exact role names to module access; unlisted roles are
parsed heuristically (`HR.Manager` → manage `hr`, `Sales.Viewer` → read `sales`,
anything `*.Admin`/`Owner` → full). See [`roles.yaml`](roles.yaml).

Pass a user's roles per request:

```bash
curl localhost:8080/v1/chat -H 'content-type: application/json' -d '{
  "message":"delete branch LON", "session_id":"u1", "roles":["Sales.Viewer"]
}'   # -> refused: Sales.Viewer has no rights over org/branches
```

If `roles` is omitted, the agent adopts the roles from the authenticated ERP
session (per-user JWT, AUTH-05).

## 4. After editing

Restart the server/CLI to reload. Verify with `GET /v1/plugins` or the CLI
banner. Errors (if any) are listed in `GET /health → plugins.errors`.
