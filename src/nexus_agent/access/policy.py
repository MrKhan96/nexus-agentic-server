"""Role-based access control: the agent reflects the acting user's roles.

Every user carries roles (from their JWT / the login response, AUTH-05). The
policy turns those roles into an :class:`AccessGrant` describing which business
modules they may **read** and which they may **change**. The agent then only
exposes the tools that grant permits, and tells the user (in-prompt) what scope
it is operating under.

Rules are heuristic by default (parse ``Module.Action`` role names) and can be
overridden per-deployment with a ``roles.yaml``/``roles.json`` file in the
plugins dir - so admins extend RBAC without code changes.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..config import settings

try:
    import yaml  # type: ignore
    _HAVE_YAML = True
except Exception:  # pragma: no cover
    _HAVE_YAML = False

# All business modules the suite knows about.
_ALL_MODULES = {"core", "admin", "org", "hr", "pm", "sales"}
# Everyone can always read these.
_BASE_READ = {"core"}

# role-name prefix -> module
_PREFIX_MODULE = {
    "enterprise": "org", "finance": "org", "org": "org", "gl": "org",
    "user": "admin", "users": "admin", "role": "admin", "roles": "admin",
    "tenant": "admin", "tenants": "admin", "admin": "admin", "rbac": "admin",
    "hr": "hr", "people": "hr", "employee": "hr",
    "pm": "pm", "project": "pm", "projects": "pm",
    "sales": "sales", "crm": "sales", "customer": "sales",
}
# action-token stems that imply write access (matched by prefix, so "manager",
# "editor", "creator", "maintainer" all count).
_WRITE_STEMS = ("manage", "manager", "writ", "admin", "creat", "edit", "updat",
                "delet", "owner", "full", "maintain", "operat", "lead", "contrib")


def _implies_write(tokens: list[str]) -> bool:
    return any(any(t.startswith(stem) for stem in _WRITE_STEMS) for t in tokens)
# roles that grant everything
_SUPER_ROLES = {"owner", "superadmin", "super_admin", "platform.admin", "enterprise.manager", "administrator"}


@dataclass(slots=True)
class AccessGrant:
    read_modules: set[str] = field(default_factory=lambda: set(_ALL_MODULES))
    manage_modules: set[str] = field(default_factory=lambda: set(_ALL_MODULES))
    roles: list[str] = field(default_factory=list)

    @property
    def read_only(self) -> bool:
        return not self.manage_modules

    def describe(self) -> str:
        if self.read_modules >= _ALL_MODULES and self.manage_modules >= _ALL_MODULES:
            return "full administrative access to all modules"
        read = ", ".join(sorted(self.read_modules)) or "none"
        manage = ", ".join(sorted(self.manage_modules)) or "none (read-only)"
        return f"read access to [{read}]; write access to [{manage}]"


class AccessPolicy:
    def __init__(self, role_map: Optional[dict] = None) -> None:
        self._role_map = role_map or _load_role_map()

    def resolve(self, roles: Optional[list[str]]) -> AccessGrant:
        # Unknown roles (e.g. dev/service-account) => full access.
        if not roles:
            return AccessGrant(roles=[])

        read: set[str] = set(_BASE_READ)
        manage: set[str] = set()

        for role in roles:
            r = role.strip()
            rl = r.lower()
            if rl in _SUPER_ROLES or "admin" in rl.split(".")[-1:]:
                return AccessGrant(set(_ALL_MODULES), set(_ALL_MODULES), roles=roles)

            # explicit override from roles.yaml wins
            if r in self._role_map or rl in self._role_map:
                spec = self._role_map.get(r) or self._role_map.get(rl)
                if spec.get("full"):
                    return AccessGrant(set(_ALL_MODULES), set(_ALL_MODULES), roles=roles)
                read |= {m.lower() for m in spec.get("read", [])}
                manage |= {m.lower() for m in spec.get("manage", [])}
                read |= manage
                continue

            # heuristic: "Module.Action"
            parts = rl.replace("-", ".").replace("_", ".").split(".")
            module = None
            for tok in parts:
                if tok in _PREFIX_MODULE:
                    module = _PREFIX_MODULE[tok]
                    break
            if module is None:
                continue
            read.add(module)
            if _implies_write(parts):
                manage.add(module)

        return AccessGrant(read_modules=read, manage_modules=manage, roles=roles)


def _load_role_map() -> dict:
    base = Path(getattr(settings, "plugins_dir", "config"))
    for name in ("roles.yaml", "roles.yml", "roles.json"):
        f = base / name
        if f.is_file():
            try:
                text = f.read_text(encoding="utf-8")
                data = json.loads(text) if f.suffix == ".json" else (
                    yaml.safe_load(text) if _HAVE_YAML else {})
                # normalise: {role: {read:[], manage:[], full:bool}}
                return {str(k): (v or {}) for k, v in (data or {}).items()}
            except Exception:
                return {}
    return {}
