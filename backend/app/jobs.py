"""In-process job queue.

One worker runs jobs one at a time: every stage shares the single GPU (Ollama or ComfyUI),
so running them in parallel would only thrash VRAM. Job events are broadcast to subscribers
(the WebSocket endpoint) for live progress.
"""
from __future__ import annotations

import asyncio
import logging
import time
import traceback
import uuid
from datetime import datetime, timezone
from typing import Awaitable, Callable, Literal, Optional

from pydantic import BaseModel

from . import metrics

log = logging.getLogger(__name__)

Status = Literal["queued", "running", "done", "error", "cancelled"]
Progress = Callable[[str, float], Awaitable[None]]
JobFn = Callable[[Progress], Awaitable[None]]


class Job(BaseModel):
    id: str
    project_id: str
    kind: str
    status: Status = "queued"
    message: str = ""
    progress: float = 0.0
    error: Optional[str] = None
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self._fns: dict[str, JobFn] = {}
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._subs: set[asyncio.Queue[dict]] = set()
        self._worker: Optional[asyncio.Task] = None
        self._current: Optional[tuple[str, asyncio.Task]] = None
        self._t_submit: dict[str, float] = {}   # monotonic submit time per job (queue seconds)

    def start(self) -> None:
        if self._worker is None:
            self._worker = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._worker:
            self._worker.cancel()
            self._worker = None

    def submit(self, project_id: str, kind: str, fn: JobFn) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], project_id=project_id, kind=kind, created_at=_now())
        self.jobs[job.id] = job
        self._t_submit[job.id] = time.monotonic()
        self._fns[job.id] = fn
        self._queue.put_nowait(job.id)
        self._emit(job)
        return job

    def active(self) -> bool:
        """Anything queued or running (switching modes would pull the engines out from under it)."""
        return any(j.status in ("queued", "running") for j in self.jobs.values())

    def active_for(self, project_id: str) -> Optional[Job]:
        return next((j for j in self.jobs.values()
                     if j.project_id == project_id and j.status in ("queued", "running")), None)

    async def cancel(self, job_id: str) -> None:
        job = self.jobs[job_id]
        if job.status == "queued":
            job.status, job.finished_at = "cancelled", _now()
            self._fns.pop(job_id, None)
            self._record(job, 0.0)
            self._emit(job)
        elif job.status == "running" and self._current and self._current[0] == job_id:
            self._current[1].cancel()
            try:  # stop the GPU work too
                import httpx
                from . import config
                async with httpx.AsyncClient(timeout=5) as c:
                    await c.post(f"{config.COMFY_URL}/interrupt")
            except Exception:
                pass

    def subscribe(self) -> asyncio.Queue[dict]:
        q: asyncio.Queue[dict] = asyncio.Queue(maxsize=200)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict]) -> None:
        self._subs.discard(q)

    def _emit(self, job: Job) -> None:
        event = job.model_dump()
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass  # slow client; it can re-fetch state

    def _record(self, job: Job, run_s: float, queued_s: Optional[float] = None) -> None:
        """One `job` metrics record per finished job (never raises)."""
        try:
            if queued_s is None:
                queued_s = time.monotonic() - self._t_submit.get(job.id, time.monotonic())
            self._t_submit.pop(job.id, None)
            metrics.record("job", job_id=job.id, kind=job.kind, status=job.status, project_id=job.project_id,
                           queued_s=round(queued_s, 2), run_s=round(run_s, 2), error=job.error)
        except Exception:
            log.exception("metrics record failed")

    async def _run(self) -> None:
        while True:
            job_id = await self._queue.get()
            job, fn = self.jobs[job_id], self._fns.pop(job_id, None)
            if fn is None:  # cancelled while queued
                continue
            job.status, job.started_at = "running", _now()
            t0 = time.monotonic()
            queued_s = t0 - self._t_submit.get(job_id, t0)
            self._emit(job)

            async def progress(msg: str, pct: float, job=job) -> None:
                job.message, job.progress = msg, max(0.0, min(1.0, pct))
                self._emit(job)

            token = metrics.current_job.set(job_id)  # copied into the task (and its to_thread calls)
            try:
                task = asyncio.create_task(fn(progress))
            finally:
                metrics.current_job.reset(token)
            self._current = (job_id, task)
            try:
                await task
                job.status, job.progress = "done", 1.0
            except asyncio.CancelledError:
                if self._worker is None or self._worker.cancelled():
                    raise
                job.status = "cancelled"
            except Exception as exc:  # job failures must not kill the worker
                log.error("job %s failed\n%s", job.id, traceback.format_exc())
                job.status, job.error = "error", f"{type(exc).__name__}: {exc}"
            finally:
                self._current = None
                job.finished_at = _now()
            self._record(job, time.monotonic() - t0, queued_s)
            self._emit(job)


manager = JobManager()  # the app-wide queue (main.py and the routers share it)
