"""Startup check + install: after the user picks where models run, everything that mode needs on this PC is
checked and whatever is missing is installed (models_manifest.GROUPS): ComfyUI nodes and model files, the
audio engine (Kokoro + Qwen3-TTS in its own venv) and, in local mode, the Ollama models. Server mode
installs nothing here (its models live on the servers; runtime reports what they lack).

Downloads stream from Hugging Face with resume (<file>.part), one at a time; HF_TOKEN (env) is sent when set
and never logged. Progress is in `provisioner.status` (shown on the startup screen and in Settings).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Literal, Optional

import httpx
from pydantic import BaseModel, Field

from . import config, settings_store
from .models_manifest import (AUDIO_PACKAGES, AUDIO_PYTHON, AUDIO_TORCH, GROUPS, TORCH_INDEX, VIDEO_SETS, Group)

log = logging.getLogger(__name__)

HF = "https://huggingface.co"
UV_URL = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
CHUNK = 1 << 20
State = Literal["pending", "running", "done", "failed", "skipped"]


class ItemStatus(BaseModel):
    id: str
    group: str
    label: str
    kind: str
    state: State = "pending"
    done_bytes: int = 0
    total_bytes: int = 0
    error: Optional[str] = None


class SetupStatus(BaseModel):
    state: Literal["idle", "installing", "done", "failed"] = "idle"
    message: str = ""
    items: list[ItemStatus] = Field(default_factory=list)
    started_at: Optional[float] = None


class GroupInfo(BaseModel):
    key: str
    label: str
    kind: str
    gb: float
    hint: str = ""
    installed: bool
    needed: bool
    missing: list[str] = Field(default_factory=list)


# ---------- paths ----------

class ComfyLayout(BaseModel):
    """Where a running ComfyUI keeps things (ComfyUI Desktop and portable builds differ from a git install)."""
    models: Path
    custom_nodes: Path
    python: Optional[Path] = None


_layout: Optional[ComfyLayout] = None   # from the running ComfyUI, when it answers


def _python_near(base: Path) -> Optional[Path]:
    """ComfyUI's Python next to its base folder (Desktop: .venv; git: venv; portable: python_embeded)."""
    for p in (base / ".venv" / "Scripts" / "python.exe", base / "venv" / "Scripts" / "python.exe",
              base / "python_embeded" / "python.exe", base.parent / "python_embeded" / "python.exe",
              base / ".venv" / "bin" / "python", base / "venv" / "bin" / "python"):
        if p.is_file():
            return p
    return None


async def discover_comfy() -> Optional[ComfyLayout]:
    """Ask the ComfyUI at the configured URL for its folders (GET /internal/folder_paths)."""
    global _layout
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{config.COMFY_URL}/internal/folder_paths")
        fp = r.json() if r.status_code == 200 else None
        models = Path((fp.get("checkpoints") or [])[0]).parent
        nodes = Path((fp.get("custom_nodes") or [])[0])
    except (httpx.HTTPError, ValueError, AttributeError, IndexError, TypeError):
        return _layout
    _layout = ComfyLayout(models=models, custom_nodes=nodes, python=_python_near(nodes.parent))
    return _layout


def comfy_models(s: settings_store.Settings) -> Path:
    if os.environ.get("COMFY_MODELS"):
        return Path(os.environ["COMFY_MODELS"])
    return _layout.models if _layout else Path(s.local.comfy_dir) / "models"


def comfy_nodes(s: settings_store.Settings) -> Path:
    return _layout.custom_nodes if _layout else Path(s.local.comfy_dir) / "custom_nodes"


def comfy_python(s: settings_store.Settings) -> Optional[Path]:
    p = Path(s.local.comfy_python)
    if p.is_file():
        return p
    return _layout.python if _layout else None


def audio_dir() -> Path:
    return config.ENGINES_DIR / "audio"


def audio_python() -> Path:
    return audio_dir() / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def audio_models() -> Path:
    return audio_dir() / "models"


def _packages_hash() -> str:
    return hashlib.sha1(json.dumps([AUDIO_PYTHON, AUDIO_TORCH, AUDIO_PACKAGES]).encode()).hexdigest()[:12]


def _engine_marker() -> Path:
    return audio_dir() / ".installed"


# ---------- what is needed / present ----------

def _item_id(item: tuple) -> str:
    kind = item[0]
    if kind == "hf":
        return f"hf:{item[3]}/{item[4]}"
    if kind == "node":
        return f"node:{item[1]}"
    if kind == "ollama":
        return f"ollama:{item[1]}"
    if kind == "hfdir":
        return f"hfdir:{item[2]}"
    return "engine:audio"


def _item_label(item: tuple) -> str:
    kind = item[0]
    return {"hf": lambda: item[4], "node": lambda: f"{item[1]} (ComfyUI node)", "ollama": lambda: item[1],
            "hfdir": lambda: item[2], "engine": lambda: "audio engine (Python 3.10, torch, Kokoro, Qwen3-TTS)"}[kind]()


def present(item: tuple, s: settings_store.Settings, ollama_tags: Optional[set] = None) -> Optional[bool]:
    """True/False, or None when it can't be told yet (Ollama not running)."""
    kind = item[0]
    if kind == "hf":
        return (comfy_models(s) / item[3] / item[4]).is_file()
    if kind == "node":
        return (comfy_nodes(s) / item[1]).is_dir()
    if kind == "ollama":
        if ollama_tags is None:
            return None
        return item[1] in ollama_tags or f"{item[1]}:latest" in ollama_tags
    if kind == "hfdir":
        d = audio_models() / item[2]
        return (d / "model.safetensors").is_file() and (d / "config.json").is_file()
    m = _engine_marker()
    return audio_python().is_file() and m.is_file() and m.read_text(encoding="utf-8").strip() == _packages_hash()


def group_installed(key: str, s: settings_store.Settings, ollama_tags: Optional[set] = None) -> bool:
    return all(present(i, s, ollama_tags) is not False for i in GROUPS[key].items)


def needed_groups(s: settings_store.Settings) -> list[str]:
    """Groups this mode + these settings use on this PC (dependencies first)."""
    if not settings_store.on_pc(s.mode):
        return []
    lc = s.local
    # pipeline order: images and voices come before clips and sound, so they install first
    keys = ["nodes", "qwenedit" if lc.image_model == "qwen_edit" else "sdxl", "wan5b"]
    if lc.voice_engine == "qwen3":
        keys.append("voices")
    keys += lc.video_sets if lc.video_sets is not None else [k for k in VIDEO_SETS if group_installed(k, s)]
    if lc.music:
        keys.append("music")
    if lc.foley:
        keys.append("foley")
    if s.mode == "local":
        keys.append("ollama")
    out: list[str] = []

    def add(k: str) -> None:
        for dep in GROUPS[k].needs:
            add(dep)
        if k not in out:
            out.append(k)
    for k in keys:
        add(k)
    return out


async def ollama_tags() -> Optional[set]:
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{config.OLLAMA_URL}/api/tags")
        return {m["name"] for m in r.json().get("models", [])} if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


async def groups(s: settings_store.Settings) -> list[GroupInfo]:
    """Every group with installed/needed flags (Settings → Models on this PC)."""
    tags = await ollama_tags()
    await discover_comfy()
    need = set(needed_groups(s))
    out = []
    for g in GROUPS.values():
        miss = [_item_label(i) for i in g.items if present(i, s, tags) is False]
        out.append(GroupInfo(key=g.key, label=g.label, kind=g.kind, gb=g.gb, hint=g.hint, installed=not miss,
                             needed=g.key in need, missing=miss))
    return out


async def missing(s: settings_store.Settings, keys: Optional[list[str]] = None) -> list[tuple[str, tuple]]:
    """(group, item) still to install for `keys` (default: what the mode needs); Ollama items count as missing
    when Ollama can't be asked yet (they are checked again right before pulling)."""
    tags = await ollama_tags()
    await discover_comfy()
    out, seen = [], set()
    for k in keys if keys is not None else needed_groups(s):
        for item in GROUPS[k].items:
            iid = _item_id(item)
            if iid in seen:
                continue
            seen.add(iid)
            if present(item, s, tags) is not True:
                out.append((k, item))
    return out


# ---------- installers ----------

def _hf_headers() -> dict:
    tok = os.environ.get("HF_TOKEN")
    return {"Authorization": f"Bearer {tok}"} if tok else {}


async def download(url: str, dest: Path, st: ItemStatus, headers: Optional[dict] = None, tries: int = 30) -> None:
    """Stream `url` to `dest` via <dest>.part with resume; retries (this PC's DNS drops now and then)."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, tries + 1):
        have = part.stat().st_size if part.exists() else 0
        h = dict(headers or {})
        if have:
            h["Range"] = f"bytes={have}-"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=120), follow_redirects=True) as c:
                async with c.stream("GET", url, headers=h) as r:
                    if r.status_code == 416:  # already complete
                        break
                    if r.status_code not in (200, 206):
                        body = (await r.aread())[:200].decode("utf-8", "replace")
                        if r.status_code in (401, 403, 404):
                            raise PermissionError(f"HTTP {r.status_code}: {body}")
                        raise httpx.HTTPError(f"HTTP {r.status_code}: {body}")
                    if r.status_code == 200 and have:  # server ignored the range: start over
                        have = 0
                    size = int(r.headers.get("content-length", 0)) + have
                    st.total_bytes, st.done_bytes = size, have
                    with open(part, "ab" if have else "wb") as f:
                        async for chunk in r.aiter_bytes(CHUNK):
                            f.write(chunk)
                            st.done_bytes += len(chunk)
            if not st.total_bytes or st.done_bytes >= st.total_bytes:
                break
        except PermissionError:
            raise
        except (httpx.HTTPError, OSError) as exc:
            st.error = f"retry {attempt}: {type(exc).__name__}"
            log.warning("download %s: %s (try %d)", dest.name, exc, attempt)
            await asyncio.sleep(min(60, 5 * attempt))
    else:
        raise RuntimeError(f"download failed after {tries} tries")
    size = part.stat().st_size
    if st.total_bytes and size != st.total_bytes:  # e.g. two writers appended to the same .part
        part.unlink()
        raise RuntimeError(f"size mismatch ({size} != {st.total_bytes} bytes): partial file removed, try again")
    part.replace(dest)
    st.error = None


async def _hf_file(repo: str, src: str, dest: Path, st: ItemStatus) -> None:
    await download(f"{HF}/{repo}/resolve/main/{src}", dest, st, _hf_headers())


async def _hf_dir(repo: str, dest: Path, st: ItemStatus) -> None:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as c:
        r = await c.get(f"{HF}/api/models/{repo}/tree/main", params={"recursive": "true"}, headers=_hf_headers())
    r.raise_for_status()
    files = [f for f in r.json() if f.get("type") == "file" and not f["path"].startswith(".")]
    total = sum(f.get("size", 0) for f in files)
    done = 0
    for f in files:
        out = dest / f["path"]
        if out.is_file() and out.stat().st_size == f.get("size", -1):
            done += f.get("size", 0)
            continue
        sub = ItemStatus(id="", group="", label="", kind="")
        task = asyncio.create_task(_hf_file(repo, f["path"], out, sub))
        while not task.done():
            st.total_bytes, st.done_bytes = total, done + sub.done_bytes
            await asyncio.sleep(0.5)
        await task
        done += f.get("size", 0)
    st.total_bytes = st.done_bytes = total


def comfy_problem(s: settings_store.Settings) -> Optional[str]:
    """Why ComfyUI nodes/models can't be installed here (None = ComfyUI is where Settings says, or it runs)."""
    d, py = Path(s.local.comfy_dir), Path(s.local.comfy_python)
    if _layout or ((d / "main.py").is_file() and py.is_file()):
        return None
    return (f"ComfyUI isn't installed at {d} and doesn't answer at {config.COMFY_URL}. Using ComfyUI Desktop or "
            "another install? Start it and enter its URL in Settings → This PC (if it uses port 8000, change it: "
            "DramaGenAI uses 8000). Or pick Claude + server / Inference server to render on your servers")


def _run(cmd: list, cwd: Optional[Path] = None, timeout: int = 3600) -> None:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    env = {**os.environ, "UV_HTTP_TIMEOUT": "600", "UV_HTTP_RETRIES": "10"}  # big torch wheels, flaky DNS
    try:
        p = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, timeout=timeout, creationflags=flags,
                           env=env)
    except FileNotFoundError as exc:  # "[WinError 2]" says nothing about which program is missing
        raise RuntimeError(f"not found: {cmd[0]}") from exc
    if p.returncode != 0:
        err = (p.stderr or p.stdout).decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(f"{Path(str(cmd[0])).name} failed: {' | '.join(err[-3:])[:400]}")


async def _node(folder: str, url: str, s: settings_store.Settings) -> None:
    dest = comfy_nodes(s) / folder
    python = comfy_python(s)
    if not python:  # e.g. ComfyUI Desktop with its Python somewhere we can't see
        raise RuntimeError(f"install {folder} with ComfyUI Manager (Custom Nodes Manager → search it), then restart "
                           "ComfyUI")
    if not shutil.which("git"):
        raise RuntimeError("git is not installed (needed for ComfyUI nodes): install Git for Windows")
    await asyncio.to_thread(_run, ["git", "clone", "--depth", "1", url, dest])
    req = dest / "requirements.txt"
    if req.is_file():
        await asyncio.to_thread(_run, [python, "-m", "pip", "install", "-r", req])


async def _uv(st: ItemStatus) -> Path:
    found = shutil.which("uv")
    if found:
        return Path(found)
    exe = config.ENGINES_DIR / "bin" / "uv.exe"
    exe.parent.mkdir(parents=True, exist_ok=True)
    if not exe.is_file():
        z = exe.with_name("uv.zip")
        await download(UV_URL, z, st)
        with zipfile.ZipFile(z) as zf:
            name = next(n for n in zf.namelist() if n.endswith("uv.exe"))
            exe.write_bytes(zf.read(name))
        z.unlink()
    return exe


async def _engine(st: ItemStatus) -> None:
    audio_dir().mkdir(parents=True, exist_ok=True)
    uv = await _uv(st)
    venv = audio_dir() / ".venv"
    st.total_bytes, st.done_bytes = 3, 0
    if not audio_python().is_file():
        await asyncio.to_thread(_run, [uv, "venv", "--python", AUDIO_PYTHON, venv], audio_dir())
    st.done_bytes = 1
    await _retry(lambda: asyncio.to_thread(_run, [uv, "pip", "install", "--python", audio_python(), *AUDIO_TORCH,
                                                  "--index-url", TORCH_INDEX], audio_dir()), st)
    st.done_bytes = 2
    await _retry(lambda: asyncio.to_thread(_run, [uv, "pip", "install", "--python", audio_python(), "pip",
                                                  *AUDIO_PACKAGES], audio_dir()), st)
    st.done_bytes = 3
    _engine_marker().write_text(_packages_hash(), encoding="utf-8")


async def _retry(step, st: ItemStatus, tries: int = 5):
    """uv resumes from its cache, so a dropped connection costs only the unfinished wheel."""
    for attempt in range(1, tries + 1):
        try:
            return await step()
        except RuntimeError as exc:
            if attempt == tries:
                raise
            st.error = f"retry {attempt}: {str(exc)[:120]}"
            await asyncio.sleep(10 * attempt)


async def _ollama(tag: str, st: ItemStatus) -> None:
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=600)) as c:
        async with c.stream("POST", f"{config.OLLAMA_URL}/api/pull", json={"model": tag, "stream": True}) as r:
            if r.status_code != 200:
                raise RuntimeError(f"Ollama {r.status_code}")
            async for line in r.aiter_lines():
                if not line.strip():
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise RuntimeError(d["error"])
                if d.get("total"):
                    st.total_bytes, st.done_bytes = d["total"], d.get("completed", 0)


class Provisioner:
    def __init__(self):
        self.status = SetupStatus()
        self._lock = asyncio.Lock()
        self.task: Optional[asyncio.Task] = None

    def busy(self) -> bool:
        return self.status.state == "installing"

    async def install(self, s: settings_store.Settings, kinds: Optional[set] = None,
                      keys: Optional[list[str]] = None) -> SetupStatus:
        """Install what's missing (only `kinds` of items, only `keys` groups when given)."""
        async with self._lock:
            todo = [(g, i) for g, i in await missing(s, keys) if kinds is None or i[0] in kinds]
            no_comfy = comfy_problem(s)
            if no_comfy and any(i[0] in ("node", "hf") for _, i in todo):
                # don't pour ~100 GB into a folder ComfyUI isn't in: say what's wrong, install the rest
                todo = [(g, i) for g, i in todo if i[0] not in ("node", "hf")]
                self.status.state, self.status.message = "failed", no_comfy
                if not todo:
                    return self.status
            if not todo:
                if kinds is None and self.status.state != "failed":  # a partial pass (nodes) decides nothing
                    self.status.state = "done"
                return self.status
            known = {x.id: x for x in self.status.items}
            for g, i in todo:  # missing on disk now: pending again, whatever an earlier pass reported
                if _item_id(i) in known:
                    known[_item_id(i)].state, known[_item_id(i)].error = "pending", None
            self.status.items += [ItemStatus(id=_item_id(i), group=g, label=_item_label(i), kind=i[0])
                                  for g, i in todo if _item_id(i) not in known]
            self.status.state, self.status.started_at = "installing", self.status.started_at or time.time()
            byid = {x.id: x for x in self.status.items}
            tags = None
            for g, item in todo:
                st = byid[_item_id(item)]
                st.state, st.error = "running", None
                self.status.message = f"Installing {st.label}"
                try:
                    kind = item[0]
                    if kind == "hf":
                        await _hf_file(item[1], item[2], comfy_models(s) / item[3] / item[4], st)
                    elif kind == "hfdir":
                        await _hf_dir(item[1], audio_models() / item[2], st)
                    elif kind == "node":
                        await _node(item[1], item[2], s)
                    elif kind == "engine":
                        await _engine(st)
                    elif kind == "ollama":
                        tags = tags if tags is not None else await ollama_tags()
                        if tags is None:
                            raise RuntimeError("Ollama isn't running")
                        if present(item, s, tags):
                            st.state = "done"
                            continue
                        await _ollama(item[1], st)
                    st.state = "done"
                except Exception as exc:  # keep going: one failure shouldn't stop the other downloads
                    st.state, st.error = "failed", str(exc)[:400]
                    log.warning("install %s failed: %s", st.label, exc)
            failed = [x for x in self.status.items if x.state == "failed"]
            if no_comfy and any(i[0] in ("node", "hf") for _, i in await missing(s, keys)):
                self.status.state, self.status.message = "failed", no_comfy
                return self.status
            self.status.state = "failed" if failed else "done"
            self.status.message = (f"{len(failed)} item(s) failed: " + "; ".join(f"{x.label}: {x.error}" for x in failed)
                                   if failed else "Everything is installed")
            return self.status

    def start(self, s: settings_store.Settings, keys: Optional[list[str]] = None, after=None,
              pending: bool = False) -> None:
        """Install in the background (startup screen / Settings poll the status); `after` runs when done.
        pending: something is missing, so callers see "installing" right away (not the last pass's "done")."""
        if self.task and not self.task.done():
            return
        if pending:
            self.status.state, self.status.message = "installing", "Checking models…"

        async def go():
            await self.install(s, keys=keys)
            if after:
                await after()
        self.task = asyncio.create_task(go())


provisioner = Provisioner()


async def _cli(keys: list[str]) -> int:
    s = settings_store.load()
    keys = keys or needed_groups(s)
    print("installing:", ", ".join(keys), flush=True)
    task = asyncio.create_task(provisioner.install(s, keys=keys))
    last = ""
    while not task.done():
        cur = next((x for x in provisioner.status.items if x.state == "running"), None)
        line = (f"{cur.label}: {cur.done_bytes / 1e9:.2f}/{cur.total_bytes / 1e9:.2f} GB"
                if cur and cur.total_bytes > 100 else (cur.label if cur else ""))
        if line and line != last and (not last or line.split(":")[0] != last.split(":")[0]
                                      or time.time() % 60 < 2):
            print(line, flush=True)
            last = line
        await asyncio.sleep(2)
    st = await task
    for x in st.items:
        print(f"[{x.state}] {x.label}" + (f": {x.error}" if x.error else ""), flush=True)
    return 1 if st.state == "failed" else 0


if __name__ == "__main__":  # python -m app.provision [group ...]  (default: what the saved mode needs)
    logging.basicConfig(level=logging.WARNING)
    sys.exit(asyncio.run(_cli(sys.argv[1:])))
