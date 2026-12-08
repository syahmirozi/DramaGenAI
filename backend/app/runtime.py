"""The app's runtime, chosen at startup: local (engines on this PC), server (the user's inference servers)
or Claude (Claude Code CLI for text + the keyframe check, ComfyUI + Kokoro on this PC).

Local mode starts Ollama and ComfyUI as child processes of the app (no Windows services); an engine that
is already listening on its port is used as is and left running. Claude mode starts only ComfyUI and
checks that the CLI is installed and logged in. Server mode starts nothing locally,
stops engines the app started, and checks that every role's server answers. Stopping the app
(desktop window closed -> POST /api/runtime/shutdown, or the API exiting) stops the children.
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import httpx
from pydantic import BaseModel, Field

from . import claude_client, config, settings_store

log = logging.getLogger(__name__)

START_TIMEOUT_S = {"ollama": 60, "comfyui": 240}  # ComfyUI imports torch and custom nodes first


class EngineStatus(BaseModel):
    name: str
    state: str = "stopped"            # stopped | starting | running | external | failed
    pid: Optional[int] = None
    error: Optional[str] = None


class RuntimeStatus(BaseModel):
    mode: settings_store.Mode
    started: bool = False             # a mode was chosen this session (the startup screen is done)
    ask_on_start: bool = True
    engines: list[EngineStatus] = Field(default_factory=list)
    servers: dict[str, bool] = Field(default_factory=dict)   # server id -> answers /models
    issues: list[str] = Field(default_factory=list)          # what blocks the chosen mode
    claude: Optional[dict] = None     # Claude mode: CLI {found, logged_in, method, version, error}


def _engine_url(name: str) -> str:
    return f"{config.OLLAMA_URL}/api/tags" if name == "ollama" else f"{config.COMFY_URL}/system_stats"


async def _up(url: str, headers: Optional[dict] = None, timeout: float = 3) -> bool:
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            return (await c.get(url, headers=headers)).status_code == 200
    except httpx.HTTPError:
        return False


def _kill_tree(p: subprocess.Popen) -> None:
    if p.poll() is not None:
        return
    if sys.platform == "win32":  # ollama/ComfyUI spawn helpers: take the whole tree down
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    else:
        p.terminate()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()


class Runtime:
    def __init__(self):
        self.started = False
        self.procs: dict[str, subprocess.Popen] = {}
        self.engines: dict[str, EngineStatus] = {n: EngineStatus(name=n) for n in ("ollama", "comfyui")}
        self.claude: Optional[dict] = None   # last CLI check (refreshed on start / check_claude)
        self._lock = asyncio.Lock()

    # ---------- local engines ----------

    def _command(self, name: str, s: settings_store.Settings) -> tuple[list[str], Path, dict]:
        env = dict(os.environ)
        if name == "ollama":
            exe = Path(s.local.ollama_exe)
            env.update(OLLAMA_HOST=config.OLLAMA_URL.split("://")[-1], OLLAMA_KEEP_ALIVE="5m")
            return [str(exe), "serve"], exe.parent, env
        host, port = config.COMFY_URL.split("://")[-1].rsplit(":", 1)
        return ([s.local.comfy_python, "main.py", "--listen", host, "--port", port],
                Path(s.local.comfy_dir), env)

    async def _start_engine(self, name: str, s: settings_store.Settings) -> None:
        st = self.engines[name]
        p = self.procs.get(name)
        if p and p.poll() is None:
            return
        if await _up(_engine_url(name)):  # already running (started by hand): use it, never stop it
            st.state, st.pid, st.error = "external", None, None
            return
        cmd, cwd, env = self._command(name, s)
        if not Path(cmd[0]).is_file() or not cwd.is_dir():
            st.state, st.error = "failed", f"not found: {cmd[0]} (set the path in Settings → This PC)"
            return
        config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        out = open(config.LOGS_DIR / f"{name}.log", "ab")
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        st.state, st.error = "starting", None
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        self.procs[name], st.pid = p, p.pid
        t0 = time.monotonic()
        while time.monotonic() - t0 < START_TIMEOUT_S[name]:
            if p.poll() is not None:
                st.state, st.error = "failed", f"exited with code {p.returncode}; see logs/{name}.log"
                return
            if await _up(_engine_url(name)):
                st.state = "running"
                log.info("%s started (pid %s)", name, p.pid)
                return
            await asyncio.sleep(1)
        st.state, st.error = "failed", f"didn't answer within {START_TIMEOUT_S[name]}s; see logs/{name}.log"

    def stop_engines(self, names: Optional[set[str]] = None) -> None:
        """Stop the engines this app started (external ones keep running); `names` = only those."""
        for name, p in list(self.procs.items()):
            if names is not None and name not in names:
                continue
            _kill_tree(p)
            log.info("%s stopped", name)
            self.procs.pop(name, None)
        for name, st in self.engines.items():
            if (names is None or name in names) and st.state != "external":
                st.state, st.pid = "stopped", None

    async def check_claude(self, s: Optional[settings_store.Settings] = None) -> dict:
        s = s or settings_store.load()
        self.claude = await claude_client.status(s.claude.exe)
        return self.claude

    # ---------- modes ----------

    async def start(self, mode: settings_store.Mode, ask_on_start: Optional[bool] = None) -> RuntimeStatus:
        async with self._lock:
            upd = settings_store.SettingsUpdate(mode=mode, ask_on_start=ask_on_start)
            s = settings_store.update(upd)
            if mode == "local":
                await asyncio.gather(*(self._start_engine(n, s) for n in self.engines))
            elif mode == "claude":  # Claude writes; ComfyUI renders. Ollama would only hold RAM
                self.stop_engines({"ollama"})
                await asyncio.gather(self._start_engine("comfyui", s), self.check_claude(s))
            else:
                self.stop_engines()  # nothing idles on this PC in server mode
            self.started = True
            return await self.status(s)

    async def status(self, s: Optional[settings_store.Settings] = None) -> RuntimeStatus:
        s = s or settings_store.load()
        for name, p in self.procs.items():  # notice crashed children
            if p.poll() is not None and self.engines[name].state == "running":
                self.engines[name].state, self.engines[name].error = "failed", f"exited ({p.returncode})"
        pairs = [(x, url) for x in s.servers for url in x.urls]  # a server is up when every URL answers
        checks = await asyncio.gather(*(_up(f"{url.rstrip('/')}/models",
                                            {"Authorization": f"Bearer {x.api_key}"} if x.api_key else None)
                                        for x, url in pairs))
        servers = {x.id: True for x in s.servers}
        for (x, _), ok in zip(pairs, checks):
            servers[x.id] = servers[x.id] and ok
        issues: list[str] = []
        if s.mode == "server":
            issues = settings_store.server_issues(s)
            used = {ref.server for ref in s.roles.values()} | {x.id for x in s.servers if x.video_models}
            issues += [f"{x.label} doesn't answer" for x in s.servers if x.id in used and not servers.get(x.id)]
        elif self.started:
            used = {"comfyui"} if s.mode == "claude" else set(self.engines)
            issues = [f"{e.name}: {e.error}" for e in self.engines.values()
                      if e.name in used and e.state == "failed" and e.error]
            if s.mode == "claude" and self.claude and self.claude.get("error"):
                issues.append(f"Claude Code: {self.claude['error']}")
        return RuntimeStatus(mode=s.mode, started=self.started, ask_on_start=s.ask_on_start,
                             engines=list(self.engines.values()), servers=servers, issues=issues,
                             claude=self.claude if s.mode == "claude" else None)

    def require_started(self) -> None:
        """Jobs need a chosen mode (the desktop app asks at startup)."""
        if not self.started:
            raise RuntimeError("choose where models run first (This PC, Claude + this PC, or your servers)")


runtime = Runtime()


async def autostart() -> None:
    """API startup: if the user turned off the startup question, start the remembered mode right away."""
    s = settings_store.load()
    if not s.ask_on_start:
        await runtime.start(s.mode)
