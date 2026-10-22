"""Analytics API: run metrics, model usage, system status and service logs."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException

from . import config, metrics, settings_store, storage, workflows
from .jobs import manager as jobs
from .pipeline.motion import VIDEO_MODELS

router = APIRouter(prefix="/api", tags=["insights"])


# ---------- helpers ----------

def _ts(rec: dict) -> Optional[datetime]:
    try:
        t = datetime.fromisoformat(rec["ts"])
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def dir_bytes(path: Path) -> int:
    total = 0
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        total += dir_bytes(Path(e.path))
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat().st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total


_size_cache: dict[str, tuple[float, int]] = {}


def cached_dir_bytes(path: Path, ttl: float = 30.0) -> int:
    key, now = str(path), time.monotonic()
    hit = _size_cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    n = dir_bytes(path)
    _size_cache[key] = (now, n)
    return n


# compare/results.json (benchmarks from app.compare) -> clip steps, cached by mtime
_compare_cache: dict[str, tuple[float, list[dict]]] = {}


def _compare_files() -> list[tuple[str, Path]]:
    root = config.PROJECTS_DIR
    if not root.exists():
        return []
    out = [(p.parent.parent.name, p) for p in root.glob("*/compare/results.json")]
    for p in root.glob("*/episodes/*/compare/results.json"):
        try:
            out.append((storage.episode_id(p.parents[3].name, int(p.parents[1].name[2:])), p))
        except (ValueError, IndexError):
            continue
    return out


def compare_steps() -> list[dict]:
    """Benchmark timings from model comparisons (read-only), as `clips` steps with source="compare"."""
    steps = []
    for pid, path in _compare_files():
        try:
            mtime = path.stat().st_mtime
            hit = _compare_cache.get(str(path))
            if hit and hit[0] == mtime:
                steps += hit[1]
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            recs = []
            for model, shots in (data or {}).items():
                for shot_id, info in (shots or {}).items():
                    if not isinstance(info, dict) or "seconds" not in info:
                        continue
                    recs.append({"ts": _iso(mtime), "type": "step", "job_id": None, "stage": "clips",
                                 "project_id": pid, "model": model, "seconds": float(info["seconds"]),
                                 "item": shot_id, "ok": "error" not in info, "source": "compare",
                                 **{k: info[k] for k in ("frames", "fps", "seed", "error") if k in info}})
            _compare_cache[str(path)] = (mtime, recs)
            steps += recs
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return steps


def all_records() -> list[dict]:
    """metrics.jsonl + compare backfill, oldest first."""
    recs = metrics.read() + compare_steps()
    recs.sort(key=lambda r: r.get("ts") or "")
    return recs


def in_scope(rec: dict, series_id: Optional[str], project_id: Optional[str], since: Optional[datetime]) -> bool:
    pid = rec.get("project_id") or ""
    if project_id and pid != project_id:
        return False
    if series_id and not (pid == series_id or pid.startswith(f"{series_id}-ep")):
        return False
    if since:
        t = _ts(rec)
        if t is None or t < since:
            return False
    return True


class Titles:
    """Resolves display titles for project/episode/series ids (cached per request)."""

    def __init__(self):
        self._series: dict[str, Optional[object]] = {}
        self._cache: dict[str, tuple[str, Optional[str], Optional[int]]] = {}

    def series(self, sid: str):
        if sid not in self._series:
            try:
                self._series[sid] = storage.load_series(sid)
            except (FileNotFoundError, ValueError):
                self._series[sid] = None
        return self._series[sid]

    def get(self, pid: str) -> tuple[str, Optional[str], Optional[int]]:
        """(title, series_id, episode_number)"""
        if pid in self._cache:
            return self._cache[pid]
        out: tuple[str, Optional[str], Optional[int]] = (pid, None, None)
        if m := storage.EPISODE_ID.fullmatch(pid):
            s = self.series(m[1])
            out = (f"{(s.title if s else None) or m[1]} — EP {int(m[2])}", m[1], int(m[2]))
        elif re.fullmatch(r"[a-z0-9]{10}", pid) and (config.PROJECTS_DIR / pid / "series.json").exists():
            s = self.series(pid)
            out = (f"{(s.title if s else None) or pid} (series)", pid, None)
        elif pid:
            try:
                p = storage.load(pid)
                out = ((p.story.title if p.story else None) or p.premise[:50] or pid, None, None)
            except (FileNotFoundError, ValueError, OSError):
                pass
        self._cache[pid] = out
        return out


def _scope_projects(series_id: Optional[str], project_id: Optional[str]):
    """Projects (standalone + episodes) matching the filters."""
    out = []
    for p in storage.list_all():
        out.append(p)
    for s in storage.list_series():
        out += storage.list_episodes(s.id)
    return [p for p in out if (not project_id or p.id == project_id)
            and (not series_id or p.series_id == series_id)]


# ---------- analytics ----------

@router.get("/analytics/summary")
def summary(series_id: Optional[str] = None, project_id: Optional[str] = None, days: Optional[int] = None):
    since = datetime.now(timezone.utc) - timedelta(days=days) if days else None
    recs = [r for r in all_records() if in_scope(r, series_id, project_id, since)]
    job_recs = [r for r in recs if r.get("type") == "job"]
    step_recs = [r for r in recs if r.get("type") == "step"]

    def secs(r, key):
        try:
            return float(r.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0

    totals = {"jobs": len(job_recs), "done": 0, "error": 0, "cancelled": 0,
              "run_s": round(sum(secs(r, "run_s") for r in job_recs), 1), "steps": len(step_recs)}
    for r in job_recs:
        if r.get("status") in ("done", "error", "cancelled"):
            totals[r["status"]] += 1

    by_stage: dict[str, list] = defaultdict(lambda: [0, 0.0])
    by_model: dict[tuple, list] = defaultdict(lambda: [0, 0.0])
    for r in step_recs:
        st = by_stage[r.get("stage") or "?"]
        st[0] += 1
        st[1] += secs(r, "seconds")
        if r.get("ok") is not False:  # avg time per item counts successful work only
            m = by_model[(r.get("model") or "?", r.get("stage") or "?")]
            m[0] += 1
            m[1] += secs(r, "seconds")

    # time outside jobs (compare benchmarks, CLI runs) counts toward daily/project time
    def run_time(r):
        if r.get("type") == "job":
            return secs(r, "run_s")
        return secs(r, "seconds") if not r.get("job_id") else 0.0

    daily: dict[str, list] = defaultdict(lambda: [0, 0, 0.0])
    projects: dict[str, dict] = {}
    for r in recs:
        t = _ts(r)
        if t:
            d = daily[t.astimezone().date().isoformat()]
            if r.get("type") == "job":
                d[0] += 1
                d[1] += r.get("status") == "error"
            d[2] += run_time(r)
        pid = r.get("project_id")
        if not pid:
            continue
        ps = projects.setdefault(pid, {"run_s": 0.0, "steps": 0, "jobs": 0, "models": set(), "last_ts": None})
        ps["run_s"] += run_time(r)
        if r.get("type") == "job":
            ps["jobs"] += 1
        else:
            ps["steps"] += 1
            if r.get("model"):
                ps["models"].add(r["model"])
        if r.get("ts") and (ps["last_ts"] is None or r["ts"] > ps["last_ts"]):
            ps["last_ts"] = r["ts"]

    titles = Titles()
    project_rows = []
    for pid, ps in projects.items():
        title, sid, ep = titles.get(pid)
        project_rows.append({"project_id": pid, "series_id": sid, "episode_number": ep, "title": title,
                             "run_s": round(ps["run_s"], 1), "steps": ps["steps"], "jobs": ps["jobs"],
                             "models": sorted(ps["models"]), "last_ts": ps["last_ts"]})
    project_rows.sort(key=lambda x: x["last_ts"] or "", reverse=True)

    # QC histogram: recorded qc steps, else current scores in the project files
    scores = [int(r["score"]) for r in step_recs if r.get("stage") == "qc" and isinstance(r.get("score"), (int, float))]
    if not scores:
        for p in _scope_projects(series_id, project_id):
            if p.story:
                scores += [s.qc_score for sc in p.story.scenes for s in sc.shots if s.qc_score is not None]
    qc = [{"score": n, "count": sum(1 for s in scores if s == n)} for n in range(1, 11)]

    errors = [r for r in recs if (r.get("type") == "job" and r.get("status") == "error")
              or (r.get("type") == "step" and r.get("ok") is False)]
    return {
        "totals": totals,
        "by_stage": sorted(({"stage": k, "count": v[0], "seconds": round(v[1], 1),
                             "avg_s": round(v[1] / v[0], 1) if v[0] else 0} for k, v in by_stage.items()),
                           key=lambda x: -x["seconds"]),
        "by_model": sorted(({"model": k[0], "stage": k[1], "count": v[0], "seconds": round(v[1], 1),
                             "avg_s": round(v[1] / v[0], 1) if v[0] else 0} for k, v in by_model.items()),
                           key=lambda x: (x["stage"], -x["avg_s"])),
        "daily": [{"date": k, "jobs": v[0], "errors": v[1], "run_s": round(v[2], 1)} for k, v in sorted(daily.items())],
        "projects": project_rows,
        "qc": qc,
        "recent_jobs": job_recs[-50:][::-1],
        "errors": errors[-20:][::-1],
    }


@router.get("/analytics/events")
def events(limit: int = 200, type: Optional[str] = None, project_id: Optional[str] = None):
    limit = max(1, min(limit, 5000))
    recs = [r for r in all_records() if (not type or r.get("type") == type)
            and (not project_id or r.get("project_id") == project_id)]
    return recs[-limit:][::-1]


@router.get("/analytics/models")
def models():
    try:
        s = settings_store.load()
        script = {"provider": s.script_provider,
                  "model": s.openai_model if s.script_provider == "openai" else config.SCRIPT_MODEL}
    except Exception:  # unreadable settings: report the default (never the key)
        script = {"provider": "ollama", "model": config.SCRIPT_MODEL}
    voices = [v for vs in config.VOICES.values() for v in vs]
    if config.NARRATOR_VOICE not in voices:
        voices.append(config.NARRATOR_VOICE)
    return {
        "script": script,
        "vision": config.VISION_MODEL,
        "image": [{"style": k, "checkpoint": v.checkpoint} for k, v in workflows.STYLES.items()],
        "video": [{"key": m.key, "label": m.label, "fps": m.fps, "max_s": m.max_s} for m in VIDEO_MODELS.values()],
        "tts": {"engine": "kokoro", "voices": voices},
    }


def inventory_row(p, titles: Titles) -> dict:
    pdir = storage.project_dir(p.id)
    shots = [s for sc in p.story.scenes for s in sc.shots] if p.story else []
    clips: dict[str, int] = defaultdict(int)
    for s in shots:
        if s.clip:
            clips[s.clip_model or "wan5b"] += 1
    qcs = [s.qc_score for s in shots if s.qc_score is not None]
    if p.series_id:
        title = titles.get(p.id)[0] + (f": {p.story.title}" if p.story else "")
    else:
        title = (p.story.title if p.story else None) or p.premise[:50] or p.id
    out_dir = pdir / "output"
    return {
        "project_id": p.id, "series_id": p.series_id, "episode_number": p.episode_number, "title": title,
        "video_mode": p.video_mode, "shots": len(shots), "keyframes": sum(1 for s in shots if s.keyframe),
        "clips_by_model": dict(clips), "voices": sum(1 for s in shots if all(ln.audio for ln in s.dialogue)),
        "outputs": sum(1 for f in out_dir.glob("*.mp4") if not f.name.endswith(".clean.mp4"))
        if out_dir.exists() else 0,
        "qc_avg": round(sum(qcs) / len(qcs), 1) if qcs else None,
        "duration_s": p.story.duration_s if p.story else 0.0,
        "disk_bytes": cached_dir_bytes(pdir),
    }


@router.get("/analytics/inventory")
def inventory():
    titles = Titles()
    return [inventory_row(p, titles) for p in _scope_projects(None, None)]


# ---------- system ----------

async def _get_json(client: httpx.AsyncClient, url: str):
    try:
        r = await client.get(url)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def _disk() -> dict:
    root = config.PROJECTS_DIR
    try:
        free = shutil.disk_usage(root if root.exists() else config.ROOT).free
    except OSError:
        free = 0
    return {"projects_bytes": cached_dir_bytes(root), "free_bytes": free}


@router.get("/system")
async def system():
    async with httpx.AsyncClient(timeout=2.5) as client:
        stats, ps = await asyncio.gather(_get_json(client, f"{config.COMFY_URL}/system_stats"),
                                         _get_json(client, f"{config.OLLAMA_URL}/api/ps"))
    comfy: dict = {"ok": stats is not None}
    try:
        if stats:
            dev = (stats.get("devices") or [{}])[0]
            sysinfo = stats.get("system") or {}
            comfy.update(device=dev.get("name"), vram_total=dev.get("vram_total"), vram_free=dev.get("vram_free"),
                         ram_total=sysinfo.get("ram_total"), ram_free=sysinfo.get("ram_free"))
    except (AttributeError, IndexError, TypeError):
        pass
    loaded = []
    try:
        loaded = [{"name": m.get("name") or m.get("model") or "?", "size_vram": m.get("size_vram") or 0}
                  for m in (ps or {}).get("models") or []]
    except (AttributeError, TypeError):
        pass
    try:
        disk = await asyncio.to_thread(_disk)
    except Exception:
        disk = {"projects_bytes": 0, "free_bytes": 0}
    running = next((j for j in jobs.jobs.values() if j.status == "running"), None)
    return {
        "comfyui": comfy,
        "ollama": {"ok": ps is not None, "loaded": loaded},
        "disk": disk,
        "queue": {"running": running.model_dump() if running else None,
                  "queued": sum(1 for j in jobs.jobs.values() if j.status == "queued")},
    }


# ---------- logs ----------

MAX_LINES = 2000
MAX_SCAN = 32 * 1024 * 1024  # bytes read backwards at most when filtering
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SECRETS = [
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "sk-***"),
    (re.compile(r"hf_[A-Za-z0-9]{16,}"), "hf_***"),
    (re.compile(r"Bearer\s+\S+", re.I), "Bearer ***"),
    (re.compile(r"((?:api[_-]?key|token)=)\S+", re.I), r"\1***"),
]


def redact(line: str) -> str:
    for pat, rep in _SECRETS:
        line = pat.sub(rep, line)
    return line


def log_files() -> list[Path]:
    d = config.LOGS_DIR
    if not d.exists():
        return []
    return sorted((p for p in d.iterdir() if p.is_file()), key=lambda p: p.name)


def tail(path: Path, n: int, q: Optional[str] = None) -> list[str]:
    """Last n lines (matching q, case-insensitive), reading backwards in blocks."""
    ql = q.lower() if q else None
    found: list[str] = []
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        pos = f.tell()
        scanned, rest = 0, b""
        while pos > 0 and len(found) < n and scanned < MAX_SCAN:
            size = min(65536, pos)
            pos -= size
            f.seek(pos)
            chunk = f.read(size) + rest
            scanned += size
            parts = chunk.split(b"\n")
            rest = parts[0] if pos > 0 else b""   # possibly partial first line
            body = parts[1:] if pos > 0 else parts
            for raw in reversed(body):
                line = _ANSI.sub("", raw.decode("utf-8", errors="replace").rstrip("\r"))
                if not line and not found:
                    continue  # trailing newline
                if ql and ql not in line.lower():
                    continue
                found.append(line)
                if len(found) >= n:
                    break
    return [redact(x) for x in reversed(found)]


@router.get("/logs")
def logs():
    out = []
    for p in log_files():
        try:
            st = p.stat()
            out.append({"name": p.name, "size": st.st_size, "modified": _iso(st.st_mtime)})
        except OSError:
            continue
    return out


@router.get("/logs/{name}")
def log_tail(name: str, lines: int = 200, q: Optional[str] = None):
    path = next((p for p in log_files() if p.name == name), None)  # whitelist: no path traversal
    if path is None:
        raise HTTPException(404, "log not found")
    try:
        return {"name": name, "lines": tail(path, max(1, min(lines, MAX_LINES)), q or None)}
    except OSError as exc:
        raise HTTPException(500, f"can't read log: {exc.strerror}")
