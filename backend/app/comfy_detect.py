"""Find ComfyUI on this PC: one that runs (any install, ComfyUI Desktop included) or one on disk.

On disk an install counts when main.py and its Python are there: a git/manual install (venv / .venv),
the portable build (python_embeded next to ComfyUI/), comfy-cli's workspace, or folders ComfyUI Desktop
uses. Looked at: `comfy` on PATH, the usual folders, and two levels below each drive's root.
"""
from __future__ import annotations

import json
import os
import shutil
import string
import sys
from pathlib import Path
from typing import Literal, Optional

import httpx
from pydantic import BaseModel

PORTS = (8188, 8189, 8288)            # 8000 is DramaGenAI's own API
NAMES = ("ComfyUI", "comfyui", "ComfyUI_windows_portable", "ComfyUI-portable", "comfy")


class ComfyFound(BaseModel):
    kind: Literal["running", "git", "portable", "desktop", "comfy-cli"]
    dir: Optional[str] = None        # folder with main.py
    python: Optional[str] = None
    url: Optional[str] = None        # running ones


def _python_for(d: Path) -> Optional[Path]:
    for p in (d / "venv" / "Scripts" / "python.exe", d / ".venv" / "Scripts" / "python.exe",
              d.parent / "python_embeded" / "python.exe", d / "python_embeded" / "python.exe",
              d.parent / ".venv" / "Scripts" / "python.exe",
              d / "venv" / "bin" / "python", d / ".venv" / "bin" / "python"):
        if p.is_file():
            return p
    return None


def _install(d: Path, kind: str) -> Optional[ComfyFound]:
    """`d` or its ComfyUI/ subfolder (portable) holds main.py and a Python next to it."""
    for root in (d, d / "ComfyUI"):
        if (root / "main.py").is_file() and (root / "comfy").is_dir():
            py = _python_for(root)
            if py:
                k = "portable" if (root.parent / "python_embeded").is_dir() else kind
                return ComfyFound(kind=k, dir=str(root), python=str(py))
    return None


def _candidates() -> list[tuple[Path, str]]:
    home = Path.home()
    out: list[tuple[Path, str]] = []
    exe = shutil.which("comfy") or shutil.which("comfyui")
    if exe:  # comfy-cli / a launcher on PATH: its install is near it or in comfy-cli's default workspace
        out += [(Path(exe).resolve().parent.parent, "git"), (home / "comfy" / "ComfyUI", "comfy-cli")]
    out += [(home / "comfy" / "ComfyUI", "comfy-cli"), (home / "ComfyUI", "git"),
            (home / "Documents" / "ComfyUI", "desktop"), (home / "Desktop" / "ComfyUI", "git"),
            (home / "Downloads" / "ComfyUI_windows_portable", "portable")]
    appdata, local = os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")
    if appdata:  # ComfyUI Desktop (older builds) records its base folder here
        try:
            base = json.loads((Path(appdata) / "ComfyUI" / "config.json").read_text(encoding="utf-8")).get("basePath")
            if base:
                out.append((Path(base), "desktop"))
        except (OSError, ValueError):
            pass
    if local:  # newer ComfyUI Desktop keeps its builds here
        inst = Path(local) / "Comfy-Desktop" / "ComfyUI-Installs"
        if inst.is_dir():
            out += [(p, "desktop") for p in inst.iterdir() if p.is_dir()]
    if sys.platform == "win32":
        for letter in string.ascii_uppercase:
            drive = Path(f"{letter}:/")
            if not drive.exists():
                continue
            for name in NAMES:
                out.append((drive / name, "git"))
            try:  # one more level: D:\AI\ComfyUI, D:\Tools\ComfyUI_windows_portable …
                for sub in drive.iterdir():
                    if sub.is_dir() and not sub.name.startswith(("$", "Windows", "Program", "System")):
                        out += [(sub / name, "git") for name in NAMES]
            except OSError:
                continue
    return out


def find_installs() -> list[ComfyFound]:
    seen, found = set(), []
    for d, kind in _candidates():
        try:
            hit = _install(d, kind)
        except OSError:
            continue
        key = str(Path(hit.dir).resolve()).casefold() if hit else None  # Windows paths ignore case
        if hit and key not in seen:
            seen.add(key)
            found.append(hit)
    return found


async def find_running(ports=PORTS) -> list[ComfyFound]:
    out = []
    async with httpx.AsyncClient(timeout=1.5) as c:
        for port in ports:
            url = f"http://127.0.0.1:{port}"
            try:
                r = await c.get(f"{url}/system_stats")
                if r.status_code == 200 and "comfyui_version" in r.text:
                    out.append(ComfyFound(kind="running", url=url))
            except httpx.HTTPError:
                continue
    return out


async def detect() -> list[ComfyFound]:
    """Running ones first (any install works through its URL), then installs on disk."""
    import asyncio
    running = await find_running()
    installs = await asyncio.to_thread(find_installs)
    return running + installs
