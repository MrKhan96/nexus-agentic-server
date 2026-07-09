"""Vercel serverless entrypoint.

Vercel serves the FastAPI ASGI app exported here. We add ``src`` to the import
path and pin the plugins directory to an absolute path so config-based tools load
regardless of the function's working directory.
"""
import os
import sys

_HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(_HERE, "..", "src"))
# Ensure user plugins (config/integrations, config/skills) resolve on serverless.
os.environ.setdefault("NEXUS_PLUGINS_DIR", os.path.abspath(os.path.join(_HERE, "..", "config")))

from nexus_agent.server.app import app  # noqa: E402  (path setup must come first)
