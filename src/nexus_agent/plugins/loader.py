"""Discover and load user plugins from the plugins directory.

Layout (all optional; missing dirs are fine):
    <plugins_dir>/
      integrations/*.yaml|*.yml|*.json   -> new services + their tools
      skills/*.yaml|*.yml|*.json         -> reusable capabilities / playbooks

Loading is defensive: a malformed file is skipped and recorded in ``errors``
rather than crashing the agent, so one bad plugin can't take the system down.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..config import settings
from ..mcp.http_integration import HttpIntegrationClient
from ..mcp.mock_backend import MockERPBackend
from ..mcp.spec import ToolSpec
from ..workflow.engine import Workflow
from .builder import build_integration, build_skill_workflow
from .models import IntegrationDef, SkillDef

try:
    import yaml  # type: ignore
    _HAVE_YAML = True
except Exception:  # pragma: no cover
    _HAVE_YAML = False


@dataclass(slots=True)
class PluginBundle:
    specs: list[ToolSpec] = field(default_factory=list)
    clients: dict[str, HttpIntegrationClient] = field(default_factory=dict)
    skills: list[Workflow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    loaded_files: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{len(self.specs)} tools from {len(self.clients)} external integration(s), "
                f"{len(self.skills)} skill(s); {len(self.errors)} error(s)")


def _read(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    if not _HAVE_YAML:
        raise RuntimeError("PyYAML is not installed; cannot read YAML plugins (use .json).")
    return yaml.safe_load(text)


def _iter_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    out: list[Path] = []
    for ext in ("*.yaml", "*.yml", "*.json"):
        out.extend(sorted(directory.glob(ext)))
    return out


def load_plugins(
    plugins_dir: Optional[str] = None,
    *,
    mode: Optional[str] = None,
    mock: Optional[MockERPBackend] = None,
) -> PluginBundle:
    base = Path(plugins_dir or getattr(settings, "plugins_dir", "config"))
    bundle = PluginBundle()

    # -- integrations -------------------------------------------------------
    for f in _iter_files(base / "integrations"):
        try:
            raw = _read(f)
            for item in raw if isinstance(raw, list) else [raw]:
                integ = IntegrationDef.model_validate(item)
                specs, client = build_integration(integ, mode=mode, mock=mock)
                bundle.specs.extend(specs)
                if client is not None:
                    bundle.clients[integ.name] = client
            bundle.loaded_files.append(str(f))
        except Exception as exc:  # noqa: BLE001 - defensive by design
            bundle.errors.append(f"{f.name}: {exc}")

    # -- skills -------------------------------------------------------------
    for f in _iter_files(base / "skills"):
        try:
            raw = _read(f)
            for item in raw if isinstance(raw, list) else [raw]:
                skill = SkillDef.model_validate(item)
                bundle.skills.append(build_skill_workflow(skill))
            bundle.loaded_files.append(str(f))
        except Exception as exc:  # noqa: BLE001
            bundle.errors.append(f"{f.name}: {exc}")

    return bundle
