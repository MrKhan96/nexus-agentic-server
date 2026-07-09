"""Pure-Python fallbacks for the Cython acceleration modules.

These are always importable and correct; the compiled ``_fastmatch`` / ``_tokens``
extensions (built via ``python setup.py build_ext --inplace``) implement the same
functions in C-level loops for speed on the hot paths (entity resolution across
large cached org trees, and context-budget truncation on every turn).
"""
from __future__ import annotations

from typing import Sequence


# --------------------------------------------------------------------------
# Fuzzy matching (entity name -> record resolution)
# --------------------------------------------------------------------------
def _levenshtein_ratio(a: str, b: str) -> float:
    if not a and not b:
        return 100.0
    la, lb = len(a), len(b)
    if la == 0 or lb == 0:
        return 0.0
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cost = 0 if ca == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    dist = prev[lb]
    return (1.0 - dist / max(la, lb)) * 100.0


def _token_set_bonus(q: str, c: str) -> float:
    qt, ct = set(q.split()), set(c.split())
    if not qt or not ct:
        return 0.0
    inter = len(qt & ct)
    return 100.0 * inter / len(qt)


def score(query: str, choice: str) -> float:
    """Similarity score in [0, 100], substring- and token-aware."""
    q, c = query.lower().strip(), choice.lower().strip()
    if not q or not c:
        return 0.0
    if q == c:
        return 100.0
    base = _levenshtein_ratio(q, c)
    if q in c or c in q:
        base = max(base, 88.0)
    base = max(base, _token_set_bonus(q, c))
    return base


def best_matches(
    query: str,
    choices: Sequence[str],
    limit: int = 5,
    score_cutoff: float = 0.0,
) -> list[tuple[int, float]]:
    """Return ``[(index, score), ...]`` sorted by descending score."""
    scored = [
        (i, score(query, ch)) for i, ch in enumerate(choices)
    ]
    scored = [t for t in scored if t[1] >= score_cutoff]
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored[:limit]


# --------------------------------------------------------------------------
# Token budgeting (context management)
# --------------------------------------------------------------------------
def count_tokens(text: str) -> int:
    """Fast heuristic token estimate (~4 chars/token, whitespace-aware)."""
    if not text:
        return 0
    # blend char- and word-based estimates for stability across text kinds
    chars = len(text)
    words = text.count(" ") + 1
    return int((chars / 4.0 + words * 0.75) / 2) + 1


def truncate_to_budget(text: str, max_tokens: int) -> str:
    """Trim text so its estimated token count fits ``max_tokens``."""
    if count_tokens(text) <= max_tokens:
        return text
    approx_chars = max(0, max_tokens * 4 - 16)
    return text[:approx_chars].rstrip() + " …[truncated]"
