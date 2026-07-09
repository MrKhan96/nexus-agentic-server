# cython: language_level=3, boundscheck=False, wraparound=False
"""Compiled fuzzy string matcher for entity name -> record resolution.

Same public surface as ``_fallback`` (``score``, ``best_matches``) but the
Levenshtein inner loop runs over C arrays, which dominates when resolving a
reference against hundreds of cached org entities on every mutating prompt.
"""
from libc.stdlib cimport malloc, free
from operator import itemgetter


cdef double _lev_ratio(str a, str b):
    cdef Py_ssize_t la = len(a)
    cdef Py_ssize_t lb = len(b)
    if la == 0 and lb == 0:
        return 100.0
    if la == 0 or lb == 0:
        return 0.0

    cdef int* prev = <int*>malloc((lb + 1) * sizeof(int))
    cdef int* cur = <int*>malloc((lb + 1) * sizeof(int))
    if prev == NULL or cur == NULL:
        if prev != NULL: free(prev)
        if cur != NULL: free(cur)
        raise MemoryError()

    cdef Py_ssize_t i, j
    cdef int cost, m, dist
    cdef Py_UCS4 ca

    for j in range(lb + 1):
        prev[j] = j

    for i in range(1, la + 1):
        cur[0] = i
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cost = 0 if ca == b[j - 1] else 1
            m = prev[j] + 1
            if cur[j - 1] + 1 < m:
                m = cur[j - 1] + 1
            if prev[j - 1] + cost < m:
                m = prev[j - 1] + cost
            cur[j] = m
        for j in range(lb + 1):
            prev[j] = cur[j]

    dist = prev[lb]
    free(prev)
    free(cur)

    cdef Py_ssize_t longest = la if la > lb else lb
    return (1.0 - (<double>dist) / longest) * 100.0


cdef double _token_set_bonus(str q, str c):
    qt = set(q.split())
    ct = set(c.split())
    if not qt or not ct:
        return 0.0
    cdef Py_ssize_t inter = len(qt & ct)
    return 100.0 * inter / len(qt)


cpdef double score(str query, str choice):
    cdef str q = query.lower().strip()
    cdef str c = choice.lower().strip()
    if not q or not c:
        return 0.0
    if q == c:
        return 100.0
    cdef double base = _lev_ratio(q, c)
    if (q in c) or (c in q):
        if base < 88.0:
            base = 88.0
    cdef double tb = _token_set_bonus(q, c)
    if tb > base:
        base = tb
    return base


cpdef list best_matches(str query, list choices, int limit=5, double score_cutoff=0.0):
    cdef list scored = []
    cdef Py_ssize_t i, n = len(choices)
    cdef double s
    for i in range(n):
        s = score(query, choices[i])
        if s >= score_cutoff:
            scored.append((i, s))
    scored.sort(key=itemgetter(1), reverse=True)
    if limit >= 0 and len(scored) > limit:
        scored = scored[:limit]
    return scored
