"""Declarative schemas for user-authored plugins (skills + integrations).

Non-developers extend the agent by dropping YAML/JSON files into the plugins
directory (default ``config/``) - no code changes. Two kinds:

* **Integration** (``config/integrations/*.yaml``): a new department/service and
  the tools it exposes. Each tool maps to one HTTP endpoint.
* **Skill** (``config/skills/*.yaml``): a reusable capability = trigger keywords +
  natural-language instructions (+ optional step-by-step playbook) that shape how
  the agent behaves for that scenario.

These models validate the files and are the contract the loader/builder rely on.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ---- integrations ----------------------------------------------------------
class ParamDef(BaseModel):
    name: str
    type: Literal["string", "integer", "number", "boolean", "array", "object"] = "string"
    location: Literal["path", "query", "body"] = Field("body", alias="in")
    required: bool = False
    description: str = ""
    enum: Optional[list[str]] = None

    model_config = {"populate_by_name": True}


class ToolDef(BaseModel):
    name: str
    description: str
    method: Literal["GET", "POST", "PATCH", "PUT", "DELETE"] = "GET"
    path: str
    params: list[ParamDef] = []
    mutation: bool = False
    destructive: bool = False
    idempotent: bool = True
    module: Optional[str] = None  # defaults to the integration's module

    @field_validator("name")
    @classmethod
    def _valid_name(cls, v: str) -> str:
        if not v.replace("_", "").isalnum():
            raise ValueError("tool name must be alphanumeric/underscore")
        return v


class AuthDef(BaseModel):
    type: Literal["none", "bearer"] = "none"
    token: Optional[str] = None       # literal bearer token (avoid; prefer env)
    token_env: Optional[str] = None   # name of an env var holding the token


class IntegrationDef(BaseModel):
    name: str
    description: str = ""
    module: Optional[str] = None      # business module; defaults to name
    base_url: Optional[str] = None    # None => route through the core ERP client
    auth: AuthDef = AuthDef()
    tools: list[ToolDef]

    # Transport: "direct" hits base_url+path itself. "bridge" wraps each call as
    # POST {base_url}{bridge_path} with {method, path, query, body, tenantId} -
    # used to reach a service behind an agent-bridge proxy while keeping each
    # tool's real method/path (so per-tool confirm/mutation safety is preserved).
    transport: Literal["direct", "bridge"] = "direct"
    bridge_path: str = "/api/agent-bridge/call"
    tenant_id: Optional[str] = None       # literal tenant id forwarded to the bridge
    tenant_env: Optional[str] = None      # or read the tenant id from this env var

    @field_validator("name")
    @classmethod
    def _valid_name(cls, v: str) -> str:
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError("integration name must be alphanumeric/underscore/hyphen")
        return v

    @property
    def module_name(self) -> str:
        return (self.module or self.name).lower()


# ---- skills ----------------------------------------------------------------
class StepDef(BaseModel):
    tool: str
    description: str
    group: int = 1


class SkillDef(BaseModel):
    name: str
    description: str = ""
    triggers: list[str] = []
    instructions: str = ""            # prompt overlay injected when the skill fires
    steps: list[StepDef] = []
    tools: list[str] = []             # advisory: tools this skill relies on
