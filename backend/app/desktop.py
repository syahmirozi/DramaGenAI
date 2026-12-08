"""Desktop entry point: the Tauri shell (desktop/src-tauri) starts this backend and opens a window on it.
From source: `python -m app.desktop` (backend venv). In the installer: the PyInstaller exe built from
backend/run_desktop.py (scripts/backend.spec). The window shows the startup choice (this PC or your
servers) before anything else runs.

The UI is also served on the LAN when Settings → lan_access is on (phones), else only on this PC.
"""
from __future__ import annotations

import uvicorn

from . import config, settings_store


def main() -> None:
    try:
        lan = settings_store.load().lan_access
    except Exception:  # unreadable settings: stay local-only
        lan = False
    from .main import app  # an object, not "app.main:app": works inside the frozen exe too
    uvicorn.run(app, host="0.0.0.0" if lan else "127.0.0.1", port=config.APP_PORT, log_level="info")


if __name__ == "__main__":
    main()
