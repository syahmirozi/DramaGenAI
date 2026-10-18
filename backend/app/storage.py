"""Projects and series live as folders under projects/.

    projects/<id>/project.json                          standalone drama (legacy, still supported)
    projects/<sid>/series.json                          series bible + characters/ covers/
    projects/<sid>/episodes/epNN/project.json           episode NN, project id "<sid>-epNN"
"""
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .schemas import Project, ProjectCreate, Series, SeriesCreate

EPISODE_ID = re.compile(r"([a-z0-9]{10})-ep(\d{2,3})")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


# ---------- projects / episodes ----------

def episode_id(series_id: str, number: int) -> str:
    return f"{series_id}-ep{number:02d}"


def project_dir(project_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{4,64}", project_id):
        raise ValueError(f"bad project id: {project_id!r}")
    if m := EPISODE_ID.fullmatch(project_id):
        return series_dir(m[1]) / "episodes" / f"ep{int(m[2]):02d}"
    return config.PROJECTS_DIR / project_id


def project_rel_dir(project_id: str) -> str:
    """Folder relative to projects/ (= the /files/ URL prefix)."""
    return project_dir(project_id).relative_to(config.PROJECTS_DIR).as_posix()


def create(data: ProjectCreate, *, series_id: str | None = None, episode_number: int | None = None) -> Project:
    pid = episode_id(series_id, episode_number) if series_id else uuid.uuid4().hex[:10]
    project = Project(id=pid, series_id=series_id, episode_number=episode_number, **data.model_dump())
    save(project)
    return project


def save(project: Project) -> Project:
    project.updated_at = _now()
    _write_json(project_dir(project.id) / "project.json", project.model_dump_json(indent=2))
    return project


def load(project_id: str) -> Project:
    path = project_dir(project_id) / "project.json"
    if not path.exists():
        raise FileNotFoundError(project_id)
    return Project.model_validate_json(path.read_text(encoding="utf-8"))


def _read_projects(paths) -> list[Project]:
    out = []
    for p in paths:
        try:
            out.append(Project.model_validate_json(p.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def list_all() -> list[Project]:
    """Standalone dramas (top-level project folders), newest first."""
    if not config.PROJECTS_DIR.exists():
        return []
    return sorted(_read_projects(config.PROJECTS_DIR.glob("*/project.json")),
                  key=lambda p: p.updated_at, reverse=True)


def list_episodes(series_id: str) -> list[Project]:
    return sorted(_read_projects((series_dir(series_id) / "episodes").glob("*/project.json")),
                  key=lambda p: p.episode_number or 0)


# ---------- series ----------

def series_dir(series_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]{10}", series_id):
        raise ValueError(f"bad series id: {series_id!r}")
    return config.PROJECTS_DIR / series_id


def create_series(data: SeriesCreate) -> Series:
    series = Series(id=uuid.uuid4().hex[:10], **data.model_dump())
    save_series(series)
    return series


def save_series(series: Series) -> Series:
    series.updated_at = _now()
    _write_json(series_dir(series.id) / "series.json", series.model_dump_json(indent=2))
    return series


def load_series(series_id: str) -> Series:
    path = series_dir(series_id) / "series.json"
    if not path.exists():
        raise FileNotFoundError(series_id)
    return Series.model_validate_json(path.read_text(encoding="utf-8"))


def list_series() -> list[Series]:
    if not config.PROJECTS_DIR.exists():
        return []
    out = []
    for p in config.PROJECTS_DIR.glob("*/series.json"):
        try:
            out.append(Series.model_validate_json(p.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return sorted(out, key=lambda s: s.updated_at, reverse=True)
