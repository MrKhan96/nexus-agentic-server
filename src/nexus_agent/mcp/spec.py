"""Declarative tool/endpoint specification types.

The whole MCP layer is *data-driven*: every ERP endpoint is described once as a
``ToolSpec``. From that single description we derive (a) the JSON-Schema tool
definition handed to the LLM for function calling, and (b) the concrete HTTP
request the transport executes. This keeps ~90 endpoints DRY and auditable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class ParamIn(str, Enum):
    PATH = "path"
    QUERY = "query"
    BODY = "body"


@dataclass(slots=True, frozen=True)
class Param:
    name: str
    type: str = "string"  # JSON-schema primitive: string|integer|number|boolean|array|object
    location: ParamIn = ParamIn.BODY
    required: bool = False
    description: str = ""
    enum: Optional[tuple[str, ...]] = None

    def json_schema(self) -> dict[str, Any]:
        schema: dict[str, Any] = {"type": self.type, "description": self.description}
        if self.enum:
            schema["enum"] = list(self.enum)
        if self.type == "array":
            schema["items"] = {"type": "string"}
        return schema


@dataclass(slots=True, frozen=True)
class ToolSpec:
    """One LLM tool == one ERP API operation."""

    name: str
    description: str
    method: str  # GET | POST | PATCH | PUT | DELETE
    path: str  # template, e.g. "/enterprise/branches/{id}"
    params: tuple[Param, ...] = ()
    mutation: bool = False  # create/update/delete/close -> needs confirmation (AGT-06)
    destructive: bool = False  # delete/deactivate -> extra warning (AGT-07)
    idempotent: bool = True  # controls automatic retry policy (AUTH-03 / infra)
    domain: str = "general"
    # -- routing (built-ins default to the core ERP; plugins override) -------
    integration: str = "nexus"  # which backend client executes this tool
    module: str = ""  # business module; "" => derive from domain via DOMAIN_TO_MODULE

    # -- derived views -------------------------------------------------------
    def path_params(self) -> list[Param]:
        return [p for p in self.params if p.location is ParamIn.PATH]

    def query_params(self) -> list[Param]:
        return [p for p in self.params if p.location is ParamIn.QUERY]

    def body_params(self) -> list[Param]:
        return [p for p in self.params if p.location is ParamIn.BODY]

    def to_openai_tool(self) -> dict[str, Any]:
        """Render the JSON-Schema function definition for tool calling."""
        properties = {p.name: p.json_schema() for p in self.params}
        required = [p.name for p in self.params if p.required]
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                    "additionalProperties": False,
                },
            },
        }
