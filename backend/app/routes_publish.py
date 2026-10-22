"""Publish API: readiness checks, publish metadata + light edits, publish render, cleanup, export package."""
from __future__ import annotations

from typing import Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from . import editor, publish, storage
from .deps import ensure_idle, jobs, load_project, load_series
from .jobs import Job
from .schemas import Edit, Project, PublishMeta, _now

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


# ---------- editor ----------

class EditView(BaseModel):
    edit: Edit
    saved: bool                      # False = the default edit (one clip per shot), not stored yet
    source_duration: float
    length: float                    # edited timeline length
    captions: list[tuple[float, float, str]]   # on the edited timeline (preview)
    source_captions: list[tuple[float, float, str]]   # source time, so the UI can re-time while editing


def _edit_view(project: Project, edit: Edit, saved: bool) -> EditView:
    try:
        dur = editor.validate(project, edit)
    except editor.EditError as exc:
        raise HTTPException(400, str(exc))
    src_caps = editor.source_captions(project, edit.source)
    caps = editor.map_captions(src_caps, edit) if edit.captions else []
    return EditView(edit=edit, saved=saved, source_duration=dur, length=editor.total_length(edit), captions=caps,
                    source_captions=src_caps)


@router.get("/projects/{pid}/edit", response_model=EditView)
def get_edit(pid: str):
    project = load_project(pid)
    if project.edit:
        return _edit_view(project, project.edit, True)
    try:
        return _edit_view(project, editor.default_edit(project), False)
    except editor.EditError as exc:
        raise HTTPException(400, str(exc))


@router.put("/projects/{pid}/edit", response_model=EditView)
def save_edit(pid: str, edit: Edit):
    ensure_idle(pid)
    project = load_project(pid)
    edit.updated_at = _now()
    edit.output = project.edit.output if project.edit else None
    view = _edit_view(project, edit, True)   # validates before saving
    project.edit = edit
    storage.save(project)
    return view


@router.delete("/projects/{pid}/edit", response_model=EditView)
def reset_edit(pid: str):
    ensure_idle(pid)
    project = load_project(pid)
    project.edit = None
    storage.save(project)
    return get_edit(pid)


@router.post("/projects/{pid}/edit/render", response_model=Job, status_code=202)
def render_edit(pid: str):
    ensure_idle(pid)
    project = load_project(pid)
    if not project.edit:
        raise HTTPException(400, "save the edit first")
    _edit_view(project, project.edit, True)

    async def fn(progress):
        await editor.render(pid, progress)

    return jobs.submit(pid, "edit", fn)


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
