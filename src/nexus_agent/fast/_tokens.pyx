# cython: language_level=3, boundscheck=False, wraparound=False
"""Compiled token-budget helpers used on every turn of the context manager.

Approximate (tokenizer-free) token counting and budget truncation. Runs in a
tight C loop so trimming large tool outputs / list results to the 10k-token
context budget adds negligible overhead.
"""


cpdef int count_tokens(str text):
    cdef Py_ssize_t n = len(text)
    if n == 0:
        return 0
    cdef Py_ssize_t spaces = 0
    cdef Py_ssize_t i
    cdef Py_UCS4 ch
    for i in range(n):
        ch = text[i]
        if ch == u' ' or ch == u'\n' or ch == u'\t':
            spaces += 1
    cdef double words = spaces + 1
    cdef double est = ((<double>n) / 4.0 + words * 0.75) / 2.0
    return <int>est + 1


cpdef str truncate_to_budget(str text, int max_tokens):
    if count_tokens(text) <= max_tokens:
        return text
    cdef Py_ssize_t approx_chars = max_tokens * 4 - 16
    if approx_chars < 0:
        approx_chars = 0
    return text[:approx_chars].rstrip() + u" …[truncated]"
