"""LLM provider layer. DeepSeek is the default; the interface is provider-agnostic."""
from __future__ import annotations

from .deepseek import DeepSeekClient, LLMError, LLMResponse, ToolCall

__all__ = ["DeepSeekClient", "LLMError", "LLMResponse", "ToolCall"]
