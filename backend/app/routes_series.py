"""Series API: bible (title, synopsis, storyline, characters), cover, episodes.

Full paths (no router prefix) so the episode route under /api/projects lives here too.
Series jobs are submitted with owner id = series id.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from . import storage
from .deps import ensure_idle, jobs, load_project, load_series
from .jobs import Job
from .pipeline import series as series_pipe, sheets, voice_sheets
from .schemas import (EpisodeCreate, EpisodeSummary, Project, ProjectCreate, PublishMeta, Series, SeriesCreate,
                      SeriesDetail, SeriesUpdate)

router = APIRouter(tags=["series"])

SERIES_STAGES = ("outline", "portraits", "cover", "extend", "locations", "tags", "voices")
COVER_EXTS = ("png", "jpg", "jpeg", "webp")
COVER_MAX_BYTES = 15 * 1024 * 1024


class SeriesRunRequest(BaseModel):
    char_ids: Optional[list[str]] = None     # portraits: only these characters (default look)
    looks: Optional[list[tuple[str, str]]] = None  # portraits: (character id, look id) sheets instead
    loc_ids: Optional[list[str]] = None      # locations: only these plates
    prompt: Optional[str] = None             # cover: custom prompt (default: built from the bible)
    use_characters: bool = True              # cover: lead portraits through IPAdapter
    count: int = Field(4, ge=1, le=30)       # extend: how many episode plans to add


class ConvertRequest(BaseModel):
    plan_more: int = Field(0, ge=0, le=30)   # queue an `extend` job for this many more episode plans


# ---------- summaries ----------

def episode_summary(p: Project, series: Series) -> EpisodeSummary:
    shots = [s for sc in p.story.scenes for s in sc.shots] if p.story else []
    plan = series_pipe.plan_for(series, p.episode_number)
    title = (p.story.title if p.story else None) or (plan.title if plan else f"Episode {p.episode_number}")
    return EpisodeSummary(
        id=p.id, number=p.episode_number or 0, title=title, video_mode=p.video_mode,
        has_script=p.story is not None, shots=len(shots),
        keyframes=sum(1 for s in shots if s.keyframe),
        clips=sum(1 for s in shots if s.clip and (s.clip_model or "wan5b") == p.video_mode),
        voices=sum(1 for s in shots if all(ln.audio for ln in s.dialogue)),
        duration_s=p.story.duration_s if p.story else 0.0,
        output=p.output, publish_final=p.publish.final, ready=p.publish.ready, updated_at=p.updated_at)


def detail(series: Series) -> SeriesDetail:
    eps = [episode_summary(p, series) for p in storage.list_episodes(series.id)]
    return SeriesDetail(**series.model_dump(), episodes=eps)


# ---------- series CRUD ----------

@router.get("/api/series", response_model=list[SeriesDetail])
def list_series():
    return [detail(s) for s in storage.list_series()]


@router.post("/api/series", response_model=Series, status_code=201)
def create_series(data: SeriesCreate):
    return storage.create_series(data)


@router.get("/api/series/{sid}", response_model=SeriesDetail)
def get_series(sid: str):
    return detail(load_series(sid))


def _valid_cover(sid: str, rel: str) -> bool:
    if not rel.startswith("covers/") or ".." in rel or "\\" in rel:
        return False
    return (storage.series_dir(sid) / rel).is_file()


@router.put("/api/series/{sid}", response_model=SeriesDetail)
def update_series(sid: str, data: SeriesUpdate):
    ensure_idle(sid)
    series = load_series(sid)
    changes = data.model_dump(exclude_unset=True)
    nullable = {"cover", "cover_prompt"}
    changes = {k: v for k, v in changes.items() if v is not None or k in nullable}
    if changes.get("cover") and not _valid_cover(sid, changes["cover"]):
        raise HTTPException(400, "cover must be an existing file under covers/")
    if "storyline" in changes:
        changes["storyline"] = sorted(changes["storyline"], key=lambda e: e["number"])
    merged = Series.model_validate({**series.model_dump(), **changes})
    if "cover" in changes and changes["cover"] != series.cover:
        merged.cover_seed = None
    return detail(storage.save_series(merged))


# ---------- series jobs ----------

@router.post("/api/series/{sid}/run/{stage}", response_model=Job, status_code=202)
def run_series(sid: str, stage: str, req: Optional[SeriesRunRequest] = None):
    if stage not in SERIES_STAGES:
        raise HTTPException(400, f"stage must be one of {SERIES_STAGES}")
    ensure_idle(sid)
    series = load_series(sid)
    req = req or SeriesRunRequest()
    if stage in ("portraits", "extend", "tags", "voices") and not series.characters:
        raise HTTPException(400, "write the series outline first")

    async def fn(progress):
        s = storage.load_series(sid)  # reload: edits may have landed while queued
        if stage == "outline":
            await series_pipe.generate_outline(s, progress=progress)
        elif stage == "extend":
            await series_pipe.extend(s, req.count, progress=progress)
        elif stage == "portraits" and req.looks:
            await sheets.generate_sheets(s, [tuple(x) for x in req.looks], progress=progress)
        elif stage == "portraits":
            await series_pipe.generate_portraits(s, req.char_ids, progress=progress)
        elif stage == "locations":
            await sheets.generate_plates(s, req.loc_ids, progress=progress)
        elif stage == "tags":  # re-derive every tag line from the current descriptions
            await sheets.ensure_tags(s, force=True, progress=progress)
        elif stage == "voices":  # (re)design voice sheets; char_ids = redesign those
            await voice_sheets.design_cast(s, req.char_ids, progress=progress)
        else:
            await series_pipe.generate_cover(s, req.prompt, req.use_characters, progress=progress)

    which = [f"{c}.{lk}" for c, lk in req.looks] if req.looks else req.char_ids
    kind = {"extend": f"extend (+{req.count})",
            "portraits": f"sheets ({', '.join(which)})" if which else "sheets",
            "locations": f"locations ({', '.join(req.loc_ids)})" if req.loc_ids else "locations"}.get(stage, stage)
    return jobs.submit(sid, kind, fn)


# ---------- covers ----------

@router.post("/api/series/{sid}/cover", response_model=SeriesDetail)
async def upload_cover(sid: str, file: UploadFile = File(...)):
    ensure_idle(sid)
    series = load_series(sid)
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in COVER_EXTS:
        raise HTTPException(400, "cover must be png/jpg/jpeg/webp")
    data = await file.read(COVER_MAX_BYTES + 1)
    if len(data) > COVER_MAX_BYTES:
        raise HTTPException(413, "cover is larger than 15 MB")
    if not data:
        raise HTTPException(400, "empty file")
    rel = f"covers/upload_{datetime.now().strftime('%Y%m%d-%H%M%S')}.{ext}"
    dest = storage.series_dir(sid) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    series.cover, series.cover_seed = rel, None
    return detail(storage.save_series(series))


@router.get("/api/series/{sid}/covers", response_model=list[str])
def list_covers(sid: str):
    load_series(sid)
    folder = storage.series_dir(sid) / "covers"
    if not folder.is_dir():
        return []
    files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower().lstrip(".") in COVER_EXTS]
    return [f"covers/{f.name}" for f in sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)]


# ---------- episodes ----------

@router.post("/api/series/{sid}/episodes", response_model=Project, status_code=201)
def create_episode(sid: str, data: Optional[EpisodeCreate] = None):
    series = load_series(sid)
    data = data or EpisodeCreate()
    existing = {p.episode_number for p in storage.list_episodes(sid)}
    n = data.number
    if n is None:
        n = next((e.number for e in sorted(series.storyline, key=lambda e: e.number)
                  if e.number not in existing), None)
        if n is None:
            raise HTTPException(400, "every storyline entry already has an episode; extend the storyline first")
    plan = series_pipe.plan_for(series, n)
    if plan is None:
        raise HTTPException(400, f"no storyline entry for episode {n}")
    if n in existing or (storage.project_dir(storage.episode_id(sid, n)) / "project.json").exists():
        raise HTTPException(409, f"episode {n} already exists")
    project = storage.create(
        ProjectCreate(premise=plan.synopsis, format=series.format, genre=series.genre, style=series.style,
                      target_seconds=data.target_seconds or series.episode_seconds,
                      video_mode=data.video_mode or series.video_mode),
        series_id=sid, episode_number=n)
    project.publish = PublishMeta(title=f"{series.title or 'Untitled'} — EP {n}: {plan.title}")
    return storage.save(project)


@router.post("/api/projects/{pid}/sync-characters", response_model=Project)
def sync_characters(pid: str):
    project = load_project(pid)
    if not project.series_id:
        raise HTTPException(400, "not an episode of a series")
    ensure_idle(pid)
    try:
        return series_pipe.sync_characters(project)
    except FileNotFoundError:
        raise HTTPException(404, "series not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/api/projects/{pid}/convert-to-series", response_model=SeriesDetail, status_code=201)
def convert_to_series(pid: str, req: Optional[ConvertRequest] = None):
    """Copy a standalone drama into a new series as EP 1 (the original stays as it is)."""
    req = req or ConvertRequest()
    project = load_project(pid)
    ensure_idle(pid)
    try:
        series, _ = series_pipe.convert_to_series(project)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if req.plan_more:
        run_series(series.id, "extend", SeriesRunRequest(count=req.plan_more))
    return detail(series)


# ---------- export / import (move a series or drama to another PC) ----------

async def _export(kind: str, item_id: str):
    import asyncio
    from fastapi.responses import FileResponse
    from . import config, transfer
    ensure_idle(item_id)
    name = transfer.export_name(kind, item_id)
    dest = config.DATA_DIR / "exports" / name
    try:
        await asyncio.to_thread(transfer.export, kind, item_id, dest)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return FileResponse(dest, media_type="application/zip", filename=name)


@router.get("/api/series/{sid}/export")
async def export_series(sid: str):
    """The series with every episode, sheets, voices and media as one .zip (render/compare/.trash left out)."""
    load_series(sid)
    return await _export("series", sid)


@router.get("/api/projects/{pid}/export")
async def export_project(pid: str):
    """A standalone drama as one .zip (episodes travel with their series)."""
    load_project(pid)
    return await _export("project", pid)


@router.post("/api/import")
async def import_item(file: UploadFile = File(...)):
    """A .zip from Export: never overwrites; a taken id gets a new one (and '(imported copy)')."""
    import asyncio
    import uuid
    from . import config, transfer
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(400, "choose a DramaGenAI export (.zip)")
    tmp = config.DATA_DIR / "imports" / f"{uuid.uuid4().hex[:8]}.zip"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(tmp, "wb") as out:
            while chunk := await file.read(1 << 20):
                out.write(chunk)
        try:
            return await asyncio.to_thread(transfer.import_zip, tmp)
        except (ValueError, KeyError) as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:  # a broken zip: say so instead of a 500
            raise HTTPException(400, f"couldn't read the export: {type(exc).__name__}: {exc}"[:300])
    finally:
        tmp.unlink(missing_ok=True)


# ---------- ads: product photos + logo ----------

BRIEF_EXT = {"png", "jpg", "jpeg", "webp"}


async def _save_brief_file(root, brief, kind: str, file: UploadFile):
    """Store an upload under <root>/product/ and add it to the brief (a logo replaces the old one; the old
    file stays on disk)."""
    import uuid
    from .schemas import AdBrief
    if kind not in ("photo", "logo"):
        raise HTTPException(400, "kind must be photo or logo")
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in BRIEF_EXT:
        raise HTTPException(400, "upload a png, jpg or webp image")
    rel = f"product/{kind}_{uuid.uuid4().hex[:8]}.{ext}"
    (root / "product").mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(await file.read())
    brief = (brief or AdBrief()).model_copy(deep=True)
    if kind == "logo":
        brief.logo = rel
    else:
        brief.photos.append(rel)
    return brief


def _drop_brief_file(brief, path: str):
    """Take a photo/logo out of the brief (the file is kept)."""
    if not brief:
        raise HTTPException(404, "no brief")
    brief = brief.model_copy(deep=True)
    if path not in brief.photos and path != brief.logo:
        raise HTTPException(404, "not in the brief")
    brief.photos = [p for p in brief.photos if p != path]
    brief.logo = None if brief.logo == path else brief.logo
    return brief


@router.post("/api/series/{sid}/brief/{kind}", response_model=SeriesDetail)
async def upload_series_brief_file(sid: str, kind: str, file: UploadFile = File(...)):
    ensure_idle(sid)
    series = load_series(sid)
    series.brief = await _save_brief_file(storage.series_dir(sid), series.brief, kind, file)
    return detail(storage.save_series(series))


@router.delete("/api/series/{sid}/brief", response_model=SeriesDetail)
def remove_series_brief_file(sid: str, path: str):
    ensure_idle(sid)
    series = load_series(sid)
    series.brief = _drop_brief_file(series.brief, path)
    return detail(storage.save_series(series))


@router.post("/api/projects/{pid}/brief/{kind}", response_model=Project)
async def upload_project_brief_file(pid: str, kind: str, file: UploadFile = File(...)):
    ensure_idle(pid)
    project = load_project(pid)
    if project.series_id:
        raise HTTPException(400, "episodes use the series' product photos")
    project.brief = await _save_brief_file(storage.project_dir(pid), project.brief, kind, file)
    return storage.save(project)


@router.delete("/api/projects/{pid}/brief", response_model=Project)
def remove_project_brief_file(pid: str, path: str):
    ensure_idle(pid)
    project = load_project(pid)
    project.brief = _drop_brief_file(project.brief, path)
    return storage.save(project)
