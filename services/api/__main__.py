"""Run from product root: python -m services.api. No import-time listener."""
import os

import uvicorn
from .app import create_app
from .settings import Settings
from .security import MAX_BINARY_BYTES


def main():
    if os.getenv("CANTO_RUNTIME_AUTHORIZED") != "1":
        raise SystemExit("CODE BUILD ONLY: runtime startup requires explicit CANTO_RUNTIME_AUTHORIZED=1 authorization")
    settings = Settings.from_env()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, workers=1, ws_max_size=MAX_BINARY_BYTES, access_log=False)


if __name__ == "__main__":
    main()
