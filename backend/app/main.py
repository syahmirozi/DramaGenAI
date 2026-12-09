"""DramaGenAI API.  Run from backend/:  .venv\\Scripts\\uvicorn app.main:app --port 8000"""
from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import (claude_client, config, home, routes_insights, routes_publish, routes_series, server_media,
               settings_store, storage)
from .deps import ensure_idle as _ensure_idle, load_project as _load
from .jobs import Job, manager as jobs
from .openai_client import OpenAIChat
from .runtime import RuntimeStatus, autostart, runtime
from .pipeline import motion
from .pipeline.runner import STAGES, run_stage
from .schemas import Project, ProjectCreate, ProjectSettings, Story

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Windows' registry often lacks these, and phones care about correct types
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("text/javascript", ".js")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    jobs.start()
    try:  # startup question turned off: start the remembered mode now
        await autostart()
    except Exception as exc:  # unreadable settings etc.: never block startup
        logging.getLogger(__name__).warning("runtime autostart failed: %s", exc)
    yield
    await jobs.stop()
    runtime.stop_engines()  # never leave Ollama/ComfyUI running after the app


app = FastAPI(title="DramaGenAI", lifespan=lifespan)
@app.middleware("http")
async def no_cache_html(request, call_next):
    """Always revalidate the app shell so phones pick up new builds (hashed assets can cache)."""
    response = await call_next(request)
    if response.headers.get("content-type", "").startswith("text/html") or request.url.path.endswith(".webmanifest"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


for _r in (routes_series.router, routes_insights.router, routes_publish.router):
    app.include_router(_r)


@app.get("/api/health")
async def health():
    """Mode, local engines and each inference server."""
    st = await runtime.status()
    out = {"mode": st.mode, "started": st.started, "servers": st.servers}
    for e in st.engines:
        out[e.name] = e.state in ("running", "external")
    if st.claude is not None:
        out["claude"] = bool(st.claude.get("logged_in"))
    return out


@app.get("/api/runtime", response_model=RuntimeStatus)
async def runtime_status():
    return await runtime.status()


class RuntimeStart(BaseModel):
    mode: settings_store.Mode
    ask_on_start: Optional[bool] = None


@app.post("/api/runtime/start", response_model=RuntimeStatus)
async def runtime_start(data: RuntimeStart):
    """Startup choice: this PC (starts Ollama + ComfyUI), Claude + this PC (ComfyUI; Claude Code for text)
    or the inference servers."""
    if jobs.active():
        raise HTTPException(409, "wait for the running job before switching")
    try:
        return await runtime.start(data.mode, data.ask_on_start)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/comfy/detect")
async def comfy_detect_route():
    """ComfyUI installs on this PC: running ones (any kind, by URL) and folders with main.py + Python."""
    from . import comfy_detect
    return await comfy_detect.detect()


@app.get("/api/servers/needs")
def servers_needs():
    """Server modes: each job's model on the servers (ok / pick one a server lists / missing: the serve
    command to run on the server, since vLLM can't load models over HTTP)."""
    from . import server_needs
    return server_needs.needs()


@app.get("/api/setup")
async def setup_status():
    """The startup check: install progress and every model group (installed / needed by this mode)."""
    from . import provision
    return {"status": provision.provisioner.status, "groups": await provision.groups(settings_store.load())}


class InstallRequest(BaseModel):
    groups: Optional[list[str]] = None   # None = everything the current mode needs


@app.post("/api/setup/install")
async def setup_install(data: Optional[InstallRequest] = None):
    from .models_manifest import GROUPS
    keys = (data.groups if data else None) or None
    if keys and (bad := [k for k in keys if k not in GROUPS]):
        raise HTTPException(400, f"unknown model group(s): {', '.join(bad)}")
    if jobs.active():
        raise HTTPException(409, "wait for the running job first")
    return await runtime.install(keys)


@app.post("/api/runtime/shutdown")
def runtime_shutdown():
    """Desktop window closing: stop the engines this app started."""
    runtime.stop_engines()
    return {"ok": True}


@app.get("/api/settings", response_model=settings_store.SettingsPublic)
def get_settings():
    return settings_store.public(settings_store.load())


@app.put("/api/settings", response_model=settings_store.SettingsPublic)
def put_settings(data: settings_store.SettingsUpdate):
    try:
        s = settings_store.update(data)
    except ValueError as exc:  # a role pointing at a model the server doesn't serve: nothing is saved
        raise HTTPException(400, str(exc))
    from .runtime import apply_comfy_url
    apply_comfy_url(s)  # a new ComfyUI URL counts right away
    return settings_store.public(s)


@app.get("/api/home", response_model=home.HomeInfo)
def get_home():
    """The data folder (settings, logs, projects, engines) and whether a new one waits for a restart."""
    return home.info()


class HomeChoice(BaseModel):
    path: str


@app.put("/api/home", response_model=home.HomeInfo)
def put_home(data: HomeChoice):
    try:
        return home.choose(data.path)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class ClaudeProbe(BaseModel):
    ok: bool


@app.post("/api/settings/claude/test")
async def test_claude():
    """Is the Claude Code CLI installed and logged in, and do the chosen models answer? (one tiny request each)"""
    s = settings_store.load()
    st = await runtime.check_claude(s)
    models: dict[str, Optional[str]] = {}
    if st.get("logged_in"):
        for m in dict.fromkeys((s.claude.model, s.claude.vision_model)):
            try:
                await claude_client.ClaudeCli(m, s.claude.exe, timeout=120).chat_json(
                    [{"role": "user", "content": 'Reply with {"ok": true}.'}], ClaudeProbe)
                models[m] = None
            except Exception as exc:
                models[m] = str(exc)[:300]
    return {**st, "models": models}


@app.post("/api/settings/servers/{server_id}/test")
async def test_server(server_id: str):
    """List the server's models, find which answer chat requests (the rest can be video models) and
    remember both on the server entry."""
    s = settings_store.load()
    srv = s.server(server_id)
    if not srv:
        raise HTTPException(404, "no such server")
    found, model_urls, errors = [], {}, []
    for url in srv.urls:  # one model per vLLM port: every URL is probed, each model remembers its URL
        try:
            got = await OpenAIChat(srv.api_key, "", url, name=srv.label).probe()
        except Exception as exc:
            errors.append(str(exc))
            continue
        for m in got:
            if m["id"] not in model_urls:
                model_urls[m["id"]] = url
                found.append({**m, "url": url})
    if errors and not found:
        raise HTTPException(400, " · ".join(errors))
    ids = [m["id"] for m in found]
    srv.models, srv.chat_models = ids, [m["id"] for m in found if m["chat"]]
    srv.model_urls = model_urls
    srv.voices = await server_media.list_voices(srv)
    settings_store.save(s)
    return {"ok": True, "models": found, "voices": srv.voices, "errors": errors, "settings": settings_store.public(s)}


@app.get("/api/video-models", response_model=list[motion.VideoModeInfo])
def list_video_models():
    """Pan/zoom, local ComfyUI models and cloud models (with price estimate and whether a key is set)."""
    return list(motion.video_modes().values())


@app.get("/api/projects", response_model=list[Project])
def list_projects():
    return storage.list_all()


@app.post("/api/projects", response_model=Project, status_code=201)
def create_project(data: ProjectCreate):
    return storage.create(data)


@app.get("/api/projects/{project_id}", response_model=Project)
def get_project(project_id: str):
    return _load(project_id)


@app.patch("/api/projects/{project_id}", response_model=Project)
def update_settings(project_id: str, data: ProjectSettings):
    _ensure_idle(project_id)
    project = _load(project_id)
    for k, v in data.model_dump(exclude_none=True).items():
        setattr(project, k, v)
    return storage.save(project)


@app.put("/api/projects/{project_id}/story", response_model=Project)
def update_story(project_id: str, story: Story):
    """Save the user's edits to the script."""
    _ensure_idle(project_id)
    project = _load(project_id)
    project.story = story
    return storage.save(project)


@app.post("/api/projects/{project_id}/music", response_model=Project)
async def upload_music(project_id: str, file: UploadFile = File(...)):
    _ensure_idle(project_id)
    project = _load(project_id)
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in ("mp3", "wav", "m4a", "ogg", "flac"):
        raise HTTPException(400, "music must be mp3/wav/m4a/ogg/flac")
    dest = storage.project_dir(project_id) / "music" / f"bgm.{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(await file.read())
    project.music = f"music/bgm.{ext}"
    return storage.save(project)


@app.delete("/api/projects/{project_id}/music", response_model=Project)
def remove_music(project_id: str):
    """Detach the background track (the file itself is kept)."""
    project = _load(project_id)
    project.music = None
    return storage.save(project)


class RunRequest(BaseModel):
    shot_ids: Optional[list[str]] = None
    char_ids: Optional[list[str]] = None
    qc: bool = True


@app.post("/api/projects/{project_id}/run/{stage}", response_model=Job, status_code=202)
def run(project_id: str, stage: str, req: Optional[RunRequest] = None):
    if stage not in STAGES:
        raise HTTPException(400, f"stage must be one of {STAGES}")
    _ensure_idle(project_id)
    project = _load(project_id)
    if stage not in ("script", "all") and not project.story:
        raise HTTPException(400, "generate the script first")
    req = req or RunRequest()

    async def fn(progress):
        await run_stage(project_id, stage, progress, shot_ids=req.shot_ids, char_ids=req.char_ids, qc=req.qc)

    kind = stage if not req.shot_ids else f"{stage} ({', '.join(req.shot_ids)})"
    return jobs.submit(project_id, kind, fn)


# backwards-compatible alias from Phase 1
@app.post("/api/projects/{project_id}/script", response_model=Job, status_code=202)
def generate_script(project_id: str):
    return run(project_id, "script")


@app.get("/api/jobs", response_model=list[Job])
def list_jobs(project_id: Optional[str] = None):
    return [j for j in jobs.jobs.values() if project_id in (None, j.project_id)]


@app.get("/api/jobs/{job_id}", response_model=Job)
def get_job(job_id: str):
    if job_id not in jobs.jobs:
        raise HTTPException(404, "job not found")
    return jobs.jobs[job_id]


@app.post("/api/jobs/{job_id}/cancel", response_model=Job)
async def cancel_job(job_id: str):
    if job_id not in jobs.jobs:
        raise HTTPException(404, "job not found")
    await jobs.cancel(job_id)
    return jobs.jobs[job_id]


@app.websocket("/ws/jobs")
async def ws_jobs(ws: WebSocket):
    await ws.accept()
    q = jobs.subscribe()
    try:
        while True:
            await ws.send_json(await q.get())
    except WebSocketDisconnect:
        pass
    finally:
        jobs.unsubscribe(q)


def _apply_workspace() -> None:
    """Settings → workspace picks the projects folder (the DRAMA_PROJECTS_DIR env var still wins)."""
    if os.environ.get("DRAMA_PROJECTS_DIR"):
        return
    try:
        ws = settings_store.load().workspace
    except Exception:
        return
    if ws:
        config.PROJECTS_DIR = Path(ws)


_apply_workspace()
try:
    from .runtime import apply_comfy_url
    apply_comfy_url(settings_store.load())
except Exception:  # unreadable settings: keep the default URL
    pass
config.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/files", StaticFiles(directory=config.PROJECTS_DIR), name="files")

_FRONTEND = config.FRONTEND_DIR
if _FRONTEND.exists():
    app.mount("/", StaticFiles(directory=_FRONTEND, html=True), name="frontend")
