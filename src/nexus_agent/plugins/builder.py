"""Turn validated plugin definitions into runtime objects.

* ``ToolDef``        -> ``ToolSpec`` (tagged with its integration + module)
* ``IntegrationDef`` -> an ``HttpIntegrationClient`` (or None => use core ERP client)
* ``SkillDef``       -> a ``Workflow`` (triggers + guidance the agent follows)
"""
from __future__ import annotations

import os
from typing import Optional

from ..mcp.http_integration import HttpIntegrationClient
from ..mcp.mock_backend import MockERPBackend
from ..mcp.spec import Param, ParamIn, ToolSpec
from ..workflow.engine import Workflow, WorkflowStep
from .models import IntegrationDef, SkillDef, ToolDef

_LOC = {"path": ParamIn.PATH, "query": ParamIn.QUERY, "body": ParamIn.BODY}


def build_tool_spec(tool: ToolDef, *, integration: str, module: str) -> ToolSpec:
    params = tuple(
        Param(
            name=p.name, type=p.type, location=_LOC[p.location],
            required=p.required, description=p.description,
            enum=tuple(p.enum) if p.enum else None,
        )
        for p in tool.params
    )
    return ToolSpec(
        name=tool.name, description=tool.description, method=tool.method, path=tool.path,
        params=params, mutation=tool.mutation, destructive=tool.destructive,
        idempotent=tool.idempotent, domain=integration,
        integration=integration, module=tool.module or module,
    )


def build_integration(
    integ: IntegrationDef, *, mode: Optional[str], mock: Optional[MockERPBackend]
) -> tuple[list[ToolSpec], Optional[HttpIntegrationClient]]:
    module = integ.module_name
    specs = [build_tool_spec(t, integration=integ.name, module=module) for t in integ.tools]
    client: Optional[HttpIntegrationClient] = None
    if integ.base_url:
        tenant_id = integ.tenant_id or (os.environ.get(integ.tenant_env) if integ.tenant_env else None)
        client = HttpIntegrationClient(
            name=integ.name, base_url=integ.base_url,
            auth_bearer=integ.auth.token, auth_bearer_env=integ.auth.token_env,
            mode=mode, mock=mock,
            bridge=(integ.transport == "bridge"),
            bridge_path=integ.bridge_path,
            tenant_id=tenant_id,
        )
    # base_url is None => tools route through the core ERP client ("nexus").
    if client is None:
        specs = [_retag_nexus(s) for s in specs]
    return specs, client


def _retag_nexus(spec: ToolSpec) -> ToolSpec:
    # ToolSpec is a frozen slots dataclass; rebuild with integration="nexus".
    from dataclasses import replace
    return replace(spec, integration="nexus")


def build_skill_workflow(skill: SkillDef) -> Workflow:
    steps = tuple(
        WorkflowStep(order=i + 1, tool=s.tool, description=s.description, group=s.group)
        for i, s in enumerate(skill.steps)
    )
    notes = skill.instructions.strip()
    return Workflow(
        name=skill.name,
        description=skill.description or skill.name,
        triggers=tuple(t.lower() for t in skill.triggers),
        steps=steps,
        notes=notes,
    )
