"""PyInstaller entry for the desktop backend (scripts/backend.spec): same as `python -m app.desktop`."""
import sys

if sys.stdout is None or sys.stderr is None:  # windowed exe started without redirected output
    from app import config
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    _log = open(config.LOGS_DIR / "api.log", "a", buffering=1, encoding="utf-8")
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log

from app.desktop import main  # noqa: E402

if __name__ == "__main__":
    main()
