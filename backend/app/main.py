"""DramaGenAI API.  Run from backend/:  .venv\\Scripts\\uvicorn app.main:app --port 8000"""
from __future__ import annotations

import asyncio
import logging
import mimetypes
from contextlib import asynccontextmanager
from typing import Optional

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import (config, llm as llm_choice, ollama_service, routes_insights, routes_publish, routes_series,
               settings_store, storage)
from .deps import ensure_idle as _ensure_idle, load_project as _load
from .jobs import Job, manager as jobs
from .openai_client import OpenAIChat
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
    try:  # Ollama runs only while a setting uses it (also after a reboot)
        await asyncio.to_thread(ollama_service.apply)
    except Exception as exc:  # unreadable settings etc.: never block startup
        logging.getLogger(__name__).warning("Ollama service check failed: %s", exc)
    yield
    await jobs.stop()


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


async def _up(client: httpx.AsyncClient, url: str, headers: Optional[dict] = None) -> bool:
    try:
        return (await client.get(url, headers=headers)).status_code == 200
    except httpx.HTTPError:
        return False


@app.get("/api/health")
async def health():
    """Local engines, each inference server, and whether local Ollama is used at all."""
    s = settings_store.load()
    out = {"script_provider": s.script_provider, "ollama_needed": llm_choice.ollama_needed(s)}
    async with httpx.AsyncClient(timeout=3) as client:
        checks = [_up(client, f"{config.OLLAMA_URL}/api/tags"), _up(client, f"{config.COMFY_URL}/system_stats")]
        checks += [_up(client, f"{x.base_url}/models", {"Authorization": f"Bearer {x.api_key}"} if x.api_key else None)
                   for x in s.servers]
        res = await asyncio.gather(*checks)
    out["ollama"], out["comfyui"] = res[0], res[1]
    out["servers"] = {x.id: ok for x, ok in zip(s.servers, res[2:])}
    return out


@app.get("/api/settings", response_model=settings_store.SettingsPublic)
def get_settings():
    return settings_store.public(settings_store.load())


@app.put("/api/settings", response_model=settings_store.SettingsPublic)
def put_settings(data: settings_store.SettingsUpdate):
    before = llm_choice.ollama_needed(settings_store.load())
    try:
        s = settings_store.update(data)
    except ValueError as exc:  # e.g. OpenAI without key, server without model: nothing is saved
        raise HTTPException(400, str(exc))
    if llm_choice.ollama_needed(s) != before:  # local <-> server: start or stop the Ollama service
        ollama_service.apply(s)
    return settings_store.public(s)


@app.get("/api/settings/ollama")
def ollama_status():
    """Is local Ollama used by any setting, and is its service running?"""
    return ollama_service.status()


@app.post("/api/settings/ollama/apply")
def ollama_apply():
    """Start or stop the Ollama service to match the settings (e.g. after it was changed by hand)."""
    return ollama_service.apply()


@app.post("/api/settings/servers/{server_id}/test")
async def test_server(server_id: str):
    """List the server's models, find which answer chat requests (the rest can be video models) and
    remember both on the server entry."""
    s = settings_store.load()
    srv = s.server(server_id)
    if not srv:
        raise HTTPException(404, "no such server")
    try:
        found = await OpenAIChat(srv.api_key, "", srv.base_url, name=srv.label).probe()
    except Exception as exc:
        raise HTTPException(400, str(exc))
    ids = [m["id"] for m in found]
    srv.models, srv.chat_models = ids, [m["id"] for m in found if m["chat"]]
    settings_store.save(s)
    return {"ok": True, "models": found, "settings": settings_store.public(s)}


@app.get("/api/video-models", response_model=list[motion.VideoModeInfo])
def list_video_models():
    """Pan/zoom, local ComfyUI models and cloud models (with price estimate and whether a key is set)."""
    return list(motion.video_modes().values())


@app.post("/api/settings/openai/test")
async def test_openai():
    """Check the saved key and list chat models it can use."""
    s = settings_store.load()
    key = s.effective_key()
    if not key:
        raise HTTPException(400, "no OpenAI API key saved")
    try:
        models = await OpenAIChat(key, s.openai_model, s.openai_base_url).list_models()
    except Exception as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "models": models, "model_available": s.openai_model in models}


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


config.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/files", StaticFiles(directory=config.PROJECTS_DIR), name="files")

_FRONTEND = config.ROOT / "frontend" / "dist"
if _FRONTEND.exists():
    app.mount("/", StaticFiles(directory=_FRONTEND, html=True), name="frontend")
