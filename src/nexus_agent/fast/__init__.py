"""Acceleration layer facade.

Imports the compiled Cython extensions when available and transparently falls
back to the pure-Python implementations otherwise. Callers just do::

    from nexus_agent.fast import best_matches, count_tokens, truncate_to_budget

``ACCELERATED`` reports which path is active (handy for diagnostics / the CLI banner).
"""
from __future__ import annotations

from typing import Sequence

ACCELERATED = False

try:  # compiled fuzzy matcher
    from ._fastmatch import best_matches as _best_matches, score as _score  # type: ignore
    _MATCH_ACCEL = True
except Exception:  # pragma: no cover - depends on build
    from ._fallback import best_matches as _best_matches, score as _score
    _MATCH_ACCEL = False

try:  # compiled token budgeter
    from ._tokens import count_tokens as _count_tokens, truncate_to_budget as _truncate  # type: ignore
    _TOK_ACCEL = True
except Exception:  # pragma: no cover - depends on build
    from ._fallback import count_tokens as _count_tokens, truncate_to_budget as _truncate
    _TOK_ACCEL = False

ACCELERATED = _MATCH_ACCEL and _TOK_ACCEL


def best_matches(query: str, choices: Sequence[str], limit: int = 5,
                 score_cutoff: float = 0.0) -> list[tuple[int, float]]:
    return _best_matches(query, list(choices), limit, score_cutoff)


def score(query: str, choice: str) -> float:
    return _score(query, choice)


def count_tokens(text: str) -> int:
    return _count_tokens(text)


def truncate_to_budget(text: str, max_tokens: int) -> str:
    return _truncate(text, max_tokens)


__all__ = ["best_matches", "score", "count_tokens", "truncate_to_budget", "ACCELERATED"]
