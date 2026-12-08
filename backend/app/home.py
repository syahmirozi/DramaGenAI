"""The data folder: where everything the app makes is saved (data/, logs/, projects/, engines/).

The choice is a pointer file at a fixed place (config.HOME_POINTER, %APPDATA%\\DramaGenAI\\home.json), so the
folder can be on any drive. A new folder applies on the next start (paths are read once at import).
Switching never moves or deletes anything: settings and the run log are copied when the new folder has none,
and projects stay where they are (the projects folder setting keeps pointing at them).
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from . import config


class HomeInfo(BaseModel):
    home: str                       # in use now
    default: str
    chosen: Optional[str] = None    # in the pointer file (applies on restart if it differs)
    from_env: bool = False          # DRAMAGEN_HOME set: the pointer is ignored
    first_run: bool = False         # never chosen: the startup screen asks
    restart_needed: bool = False


def _pointer() -> Optional[str]:
    try:
        return json.loads(config.HOME_POINTER.read_text(encoding="utf-8")).get("home") or None
    except (OSError, ValueError, AttributeError):
        return None


def info() -> HomeInfo:
    chosen = _pointer()
    env = bool(os.environ.get("DRAMAGEN_HOME"))
    return HomeInfo(home=str(config.ROOT), default=str(config.DEFAULT_HOME), chosen=chosen, from_env=env,
                    first_run=chosen is None and not env,
                    restart_needed=bool(chosen) and not env and Path(chosen) != Path(config.ROOT))


def _copy_if_missing(src: Path, dest: Path) -> None:
    if src.is_file() and not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def choose(path: str) -> HomeInfo:
    """Use `path` as the data folder from the next start. Raises ValueError for a bad folder."""
    p = path.strip().strip('"')
    if not p or not os.path.isabs(p):
        raise ValueError(r"choose a full folder path, e.g. D:\DramaGenAI")
    new = Path(p)
    try:
        new.mkdir(parents=True, exist_ok=True)
        probe = new / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise ValueError(f"can't write to {new}: {exc.strerror or exc}") from exc
    if new.resolve() != Path(config.ROOT).resolve():
        _carry_over(new)
    config.HOME_POINTER.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.HOME_POINTER.with_suffix(".tmp")
    tmp.write_text(json.dumps({"home": str(new)}, indent=2), encoding="utf-8")
    tmp.replace(config.HOME_POINTER)
    return info()


def _carry_over(new: Path) -> None:
    """Copy settings + run log into the new folder (if it has none) and keep the projects where they are."""
    old_settings = config.DATA_DIR / "settings.json"
    new_settings = new / "data" / "settings.json"
    fresh = not new_settings.exists()
    _copy_if_missing(old_settings, new_settings)
    _copy_if_missing(config.DATA_DIR / "metrics.jsonl", new / "data" / "metrics.jsonl")
    if not fresh or not new_settings.exists():
        return
    projects = Path(config.PROJECTS_DIR)
    has_projects = projects.is_dir() and any(projects.iterdir())
    if not has_projects or (new / "projects").resolve() == projects.resolve():
        return
    d = json.loads(new_settings.read_text(encoding="utf-8"))
    if not d.get("workspace"):  # existing series stay readable without moving gigabytes of media
        d["workspace"] = str(projects)
        new_settings.write_text(json.dumps(d, indent=2), encoding="utf-8")
