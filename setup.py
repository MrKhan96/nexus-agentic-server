"""
Setup script whose only job is to (optionally) compile the Cython acceleration
modules in ``nexus_agent.fast``.

The whole system runs with pure-Python fallbacks (see ``nexus_agent/fast/__init__.py``),
so this build step is *optional*. Compile it for the extra speed:

    python setup.py build_ext --inplace

If Cython or a C compiler is unavailable the build is skipped gracefully and the
package still imports and runs.
"""
from __future__ import annotations

import os
from setuptools import setup

FAST_DIR = os.path.join("src", "nexus_agent", "fast")

ext_modules = []
try:
    from Cython.Build import cythonize  # type: ignore

    pyx_files = [
        os.path.join(FAST_DIR, "_fastmatch.pyx"),
        os.path.join(FAST_DIR, "_tokens.pyx"),
    ]
    pyx_files = [p for p in pyx_files if os.path.exists(p)]
    if pyx_files:
        ext_modules = cythonize(
            pyx_files,
            compiler_directives={"language_level": "3", "boundscheck": False, "wraparound": False},
        )
except Exception as exc:  # pragma: no cover - build environment dependent
    print(f"[setup] Cython unavailable ({exc!r}); building without native acceleration.")

setup(
    name="nexus-agent",
    packages=["nexus_agent", "nexus_agent.fast"],
    package_dir={"": "src"},
    ext_modules=ext_modules,
)
