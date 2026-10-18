"""Publish API: readiness checks, publish metadata + light edits, publish render, cleanup, export package."""
from __future__ import annotations

from typing import Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from . import publish, storage
from .deps import ensure_idle, jobs, load_project, load_series
from .jobs import Job
from .schemas import Project, PublishMeta

router = APIRouter(prefix="/api", tags=["publish"])

Kind = Literal["project", "series"]


def _bad(fn, *args, **kw):
    """Run publish logic; its PublishError becomes a 400, a missing owner a 404."""
    try:
        return fn(*args, **kw)
    except publish.PublishError as exc:
        raise HTTPException(400, str(exc))
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(404, f"not found: {exc}")


@router.get("/publish/series/{sid}")
def publish_series(sid: str):
    return publish.series_view(load_series(sid))


@router.get("/publish/projects/{pid}")
def publish_project(pid: str):
    return publish.episode_view(load_project(pid))


@router.put("/projects/{pid}/publish", response_model=Project)
def save_publish(pid: str, meta: PublishMeta):
    ensure_idle(pid)
    project = load_project(pid)
    try:
        project.publish = publish.validate_meta(project, meta)
    except publish.PublishError as exc:
        raise HTTPException(400, str(exc))
    return storage.save(project)


@router.post("/projects/{pid}/publish/render", response_model=Job, status_code=202)
def render_publish(pid: str):
    ensure_idle(pid)
    project = load_project(pid)
    try:
        publish.source_path(project)
    except publish.PublishError as exc:
        raise HTTPException(400, str(exc))

    async def fn(progress):
        await publish.render_publish(pid, progress)

    return jobs.submit(pid, "publish", fn)


@router.get("/projects/{pid}/subtitles.srt")
def subtitles(pid: str):
    project = load_project(pid)
    if not project.story:
        raise HTTPException(400, "no script yet")
    title = publish.safe_name(project.publish.title or project.story.title or pid, pid)
    ascii_name = title.encode("ascii", "ignore").decode().strip() or pid
    return Response(publish.srt_text(project), media_type="text/plain; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{ascii_name}.srt"; filename*=UTF-8\'\'{quote(title)}.srt'})


@router.post("/publish/series/{sid}/package", response_model=Job, status_code=202)
def build_package(sid: str):
    ensure_idle(sid)
    load_series(sid)
    if not any(publish.episode_video(p)[0] for p in storage.list_episodes(sid)):
        raise HTTPException(400, "no episode has a video yet")

    async def fn(progress):
        await publish.build_package(sid, progress)

    return jobs.submit(sid, "package", fn)


# ---------- cleanup ----------

class CleanupRequest(BaseModel):
    categories: Optional[list[str]] = None
    paths: Optional[list[str]] = None


@router.get("/cleanup/{kind}/{oid}")
def cleanup_report(kind: Kind, oid: str):
    return _bad(publish.report, kind, oid)


@router.post("/cleanup/{kind}/{oid}")
def cleanup(kind: Kind, oid: str, req: CleanupRequest):
    ensure_idle(oid)
    return _bad(publish.move_to_trash, kind, oid, req.categories, req.paths)


@router.post("/cleanup/{kind}/{oid}/trash/restore")
def restore(kind: Kind, oid: str):
    ensure_idle(oid)
    return _bad(publish.restore_trash, kind, oid)


@router.delete("/cleanup/{kind}/{oid}/trash")
def empty(kind: Kind, oid: str):
    ensure_idle(oid)
    return _bad(publish.empty_trash, kind, oid)
