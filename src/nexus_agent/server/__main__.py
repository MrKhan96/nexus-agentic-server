"""``python -m nexus_agent.server`` -> launch the API with uvicorn."""
from __future__ import annotations

import uvicorn

from ..config import settings


def main() -> None:
    uvicorn.run(
        "nexus_agent.server.app:app",
        host=settings.server_host,
        port=settings.server_port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
