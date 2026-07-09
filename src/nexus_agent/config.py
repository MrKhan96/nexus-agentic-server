"""Central configuration for the Nexus AI Agent.

All settings are loaded from environment variables (prefixed ``NEXUS_``) or a
``.env`` file, via ``pydantic-settings``. A single ``settings`` singleton is
imported everywhere else so configuration is defined in exactly one place.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEXUS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- LLM (DeepSeek) ----------------------------------------------------
    # NOTE: hardcoded fallback for the demo so it works without env config.
    # SECURITY: this key is committed to the repo — ROTATE IT after the demo,
    # and prefer setting NEXUS_DEEPSEEK_API_KEY via env instead. Env still overrides.
    deepseek_api_key: str = Field(
        default="sk-2e871aae9c02411da995227ad121db46", description="DeepSeek API key."
    )
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_fallback_model: str = "deepseek-chat"
    llm_temperature: float = 0.2
    llm_max_tokens: int = 2048
    llm_request_timeout: float = 60.0

    # ---- ERP backend -------------------------------------------------------
    erp_base_url: str = "https://demo-api.nexusaifirst.com"
    erp_api_version: str = "v1"
    erp_email: str = ""
    erp_password: str = ""
    erp_tenant_slug: str = ""
    erp_mode: Literal["live", "mock", "auto"] = "live"
    erp_request_timeout: float = 30.0

    # ---- Modules (multi-domain enterprise suite) ---------------------------
    # Comma-separated list, or "all". Controls which business modules' tools
    # are exposed to the LLM. e.g. "org,admin,core" for a live org-only demo,
    # or "all" to include hr/pm/sales.
    enabled_modules: str = "all"

    # Directory holding user-authored plugins (skills + integrations).
    plugins_dir: str = "config"

    # ---- Harness -----------------------------------------------------------
    harness_preset: str = "enterprise_safe"
    max_messages_per_hour: int = 100
    context_token_budget: int = 10_000
    list_truncate: int = 50
    max_agent_steps: int = 12
    log_level: str = "INFO"

    # ---- Server / sessions (text-input API) --------------------------------
    server_host: str = "0.0.0.0"
    server_port: int = 8080
    session_ttl_seconds: float = 3600.0   # idle session eviction
    max_sessions: int = 500               # concurrent session ceiling

    # CORS: which browser origins may call the API. "*" for any (dev), or a
    # comma-separated allow-list, e.g.
    # "https://poc.nexusaifirst.com,http://localhost:3000".
    cors_origins: str = "*"

    @property
    def cors_origin_list(self) -> list[str]:
        raw = (self.cors_origins or "*").strip()
        if raw in {"*", ""}:
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]

    @property
    def module_allowlist(self) -> Optional[set[str]]:
        """None => all modules; otherwise the enabled set."""
        raw = (self.enabled_modules or "all").strip().lower()
        if raw in {"all", "*", ""}:
            return None
        return {m.strip() for m in raw.split(",") if m.strip()}

    @property
    def erp_api_root(self) -> str:
        """Fully-qualified API root, e.g. ``https://.../api/v1``."""
        return f"{self.erp_base_url.rstrip('/')}/api/{self.erp_api_version}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
