"""Async ComfyUI API client: upload inputs, queue a workflow, wait, fetch outputs."""
from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx

from . import config


class ComfyError(RuntimeError):
    pass


class Comfy:
    def __init__(self, url: Optional[str] = None, poll_s: float = 1.5):
        self.url = (url or config.COMFY_URL).rstrip("/")  # Settings → This PC → ComfyUI URL
        self.poll_s = poll_s
        self.client_id = uuid.uuid4().hex

    async def upload(self, path: Path, name: Optional[str] = None) -> str:
        """Upload an image to ComfyUI's input folder; returns the name to use in LoadImage."""
        async with httpx.AsyncClient(timeout=60) as c:
            files = {"image": (name or path.name, path.read_bytes(), "image/png")}
            r = await c.post(f"{self.url}/upload/image", files=files,
                             data={"overwrite": "true", "subfolder": "dramagen"})
            r.raise_for_status()
            d = r.json()
            return f"{d['subfolder']}/{d['name']}" if d.get("subfolder") else d["name"]

    async def run(self, workflow: dict, *, on_tick: Optional[Callable[[float], Awaitable[None]]] = None,
                  timeout_s: float = 3600) -> list[dict]:
        """Queue a workflow and wait. Returns output file descriptors (filename/subfolder/type)."""
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(f"{self.url}/prompt", json={"prompt": workflow, "client_id": self.client_id})
            if r.status_code != 200:
                raise ComfyError(f"workflow rejected: {r.text[:1500]}")
            pid = r.json()["prompt_id"]
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            while True:
                h = (await c.get(f"{self.url}/history/{pid}")).json()
                if pid in h:
                    break
                if loop.time() - t0 > timeout_s:
                    await c.post(f"{self.url}/interrupt")
                    raise ComfyError(f"timed out after {timeout_s:.0f}s")
                if on_tick:
                    await on_tick(loop.time() - t0)
                await asyncio.sleep(self.poll_s)
        entry = h[pid]
        status = entry.get("status", {})
        if status.get("status_str") == "error":
            msgs = [m for m in status.get("messages", []) if m[0] == "execution_error"]
            detail = msgs[0][1].get("exception_message", "") if msgs else str(status)[:800]
            raise ComfyError(f"execution error: {detail}")
        files = []
        for out in entry.get("outputs", {}).values():
            for key in ("images", "gifs", "videos", "audio"):
                files += [f for f in out.get(key, []) if f.get("type") == "output"]
        return files

    async def download(self, f: dict, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=300) as c:
            r = await c.get(f"{self.url}/view", params={k: f[k] for k in ("filename", "subfolder", "type")})
            r.raise_for_status()
            dest.write_bytes(r.content)
        return dest

    async def free(self) -> None:
        """Unload models so Ollama can use the GPU."""
        async with httpx.AsyncClient(timeout=30) as c:
            await c.post(f"{self.url}/free", json={"unload_models": True, "free_memory": True})
