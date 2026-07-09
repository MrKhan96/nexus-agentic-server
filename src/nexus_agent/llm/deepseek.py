"""DeepSeek chat-completions client.

DeepSeek exposes an OpenAI-compatible ``/chat/completions`` endpoint with native
function/tool calling, so we talk to it over plain ``httpx`` and keep the wire
format provider-agnostic. Swapping providers means swapping this one module.

Models:
  * ``deepseek-chat``     - DeepSeek-V3, fast, strong tool-calling (default).
  * ``deepseek-reasoner`` - DeepSeek-R1, deep reasoning (no tool calls; used by
                            the harness only for planning/intent when configured).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ..config import settings


class LLMError(RuntimeError):
    """Raised when the LLM provider cannot fulfil a request."""


@dataclass(slots=True)
class ToolCall:
    """A single tool invocation requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any]

    @classmethod
    def from_wire(cls, raw: dict[str, Any]) -> "ToolCall":
        fn = raw.get("function", {})
        args_raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(args_raw) if isinstance(args_raw, str) else dict(args_raw)
        except json.JSONDecodeError:
            args = {"__raw__": args_raw}
        return cls(id=raw.get("id", ""), name=fn.get("name", ""), arguments=args)


@dataclass(slots=True)
class LLMResponse:
    """Normalised model response."""

    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: dict[str, int] = field(default_factory=dict)
    model: str = ""

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


class DeepSeekClient:
    """Thin async wrapper around the DeepSeek chat-completions endpoint."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        *,
        timeout: Optional[float] = None,
    ) -> None:
        self.api_key = api_key or settings.deepseek_api_key
        self.base_url = (base_url or settings.deepseek_base_url).rstrip("/")
        self.model = model or settings.llm_model
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout or settings.llm_request_timeout,
            headers=headers,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "DeepSeekClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception_type((httpx.TransportError, httpx.HTTPStatusError)),
    )
    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        resp = await self._client.post("/chat/completions", json=payload)
        # 5xx / 429 are worth retrying; 4xx (except 429) are not.
        if resp.status_code >= 500 or resp.status_code == 429:
            resp.raise_for_status()
        if resp.status_code >= 400:
            raise LLMError(f"DeepSeek {resp.status_code}: {resp.text[:400]}")
        return resp.json()

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: str | dict[str, Any] = "auto",
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[dict[str, Any]] = None,
    ) -> LLMResponse:
        """Run one chat-completion turn and normalise the response."""
        if not self.api_key:
            raise LLMError(
                "DeepSeek API key is not configured. Set NEXUS_DEEPSEEK_API_KEY in your .env."
            )
        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": settings.llm_temperature if temperature is None else temperature,
            "max_tokens": max_tokens or settings.llm_max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice
        if response_format:
            payload["response_format"] = response_format

        try:
            data = await self._post(payload)
        except httpx.HTTPStatusError as exc:  # exhausted retries
            raise LLMError(f"DeepSeek unavailable: {exc}") from exc

        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message", {})
        tool_calls = [ToolCall.from_wire(tc) for tc in (msg.get("tool_calls") or [])]
        return LLMResponse(
            content=msg.get("content") or "",
            tool_calls=tool_calls,
            finish_reason=choice.get("finish_reason", "stop"),
            usage=data.get("usage", {}) or {},
            model=data.get("model", payload["model"]),
        )
