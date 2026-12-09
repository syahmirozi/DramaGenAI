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
from .provision import SetupStatus, audio_models, audio_python, provisioner

log = logging.getLogger(__name__)

# ComfyUI imports torch + custom nodes (Manager fetches lists) and can take minutes when RAM is tight
START_TIMEOUT_S = {"ollama": 60, "comfyui": 600, "audio": 240}
AUDIO_URL = os.environ.get("AUDIO_URL", "http://127.0.0.1:8190")
# engines each mode runs on this PC (server mode: none)
MODE_ENGINES = {"local": ("ollama", "comfyui", "audio"), "claude": ("comfyui", "audio"), "server": (),
                "claude_server": ()}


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
    setup: SetupStatus = Field(default_factory=SetupStatus)   # startup check + installs


def _engine_url(name: str) -> str:
    return {"ollama": f"{config.OLLAMA_URL}/api/tags", "comfyui": f"{config.COMFY_URL}/system_stats",
            "audio": f"{AUDIO_URL}/health"}[name]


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


WMI_HUNG = ("Windows WMI isn't answering (often after the PC ran out of memory), so ComfyUI's Python hangs "
            "while loading torch. Run scripts\\restart_wmi.ps1 as Administrator, or restart the PC")


async def _wmi_ok(python: str, timeout: float = 20) -> bool:
    """Python 3.13's platform.machine() (torch calls it on import) asks WMI; a hung WMI hangs ComfyUI forever."""
    if sys.platform != "win32":
        return True
    flags = subprocess.CREATE_NO_WINDOW
    try:
        p = await asyncio.to_thread(subprocess.run, [python, "-c", "import platform; platform.machine()"],
                                    capture_output=True, timeout=timeout, creationflags=flags)
        return p.returncode == 0
    except subprocess.TimeoutExpired:
        return False
    except OSError:
        return True  # can't tell: let the normal start report what's wrong


def apply_comfy_url(s: settings_store.Settings) -> None:
    """Settings → This PC → ComfyUI URL (the COMFY_URL env var still wins)."""
    if not os.environ.get("COMFY_URL") and s.local.comfy_url:
        config.COMFY_URL = s.local.comfy_url.strip().rstrip("/")


class Runtime:
    def __init__(self):
        self.started = False
        self.procs: dict[str, subprocess.Popen] = {}
        self.engines: dict[str, EngineStatus] = {n: EngineStatus(name=n) for n in ("ollama", "comfyui", "audio")}
        self.claude: Optional[dict] = None   # last CLI check (refreshed on start / check_claude)
        self._lock = asyncio.Lock()

    # ---------- local engines ----------

    def _command(self, name: str, s: settings_store.Settings) -> tuple[list[str], Path, dict]:
        env = dict(os.environ)
        if name == "ollama":
            exe = Path(s.local.ollama_exe)
            env.update(OLLAMA_HOST=config.OLLAMA_URL.split("://")[-1], OLLAMA_KEEP_ALIVE="5m")
            return [str(exe), "serve"], exe.parent, env
        if name == "audio":  # Kokoro + Qwen3-TTS in their own venv (provision.py installs it)
            port = AUDIO_URL.rsplit(":", 1)[-1]
            server = config.BUNDLE_DIR / "engines" / "audio_server.py"
            return ([str(audio_python()), str(server), "--port", port, "--models", str(audio_models())],
                    audio_models().parent, env)
        host, port = config.COMFY_URL.split("://")[-1].rsplit(":", 1)
        return ([s.local.comfy_python, "main.py", "--listen", host, "--port", port],
                Path(s.local.comfy_dir), env)

    async def _start_engine(self, name: str, s: settings_store.Settings) -> None:
        st = self.engines[name]
        p = self.procs.get(name)
        if p and p.poll() is None:  # our child is alive: it may have answered after a slow start
            if st.state != "running" and await _up(_engine_url(name)):
                st.state, st.error = "running", None
            return
        if await _up(_engine_url(name)):  # already running (started by hand): use it, never stop it
            st.state, st.pid, st.error = "external", None, None
            return
        cmd, cwd, env = self._command(name, s)
        if name == "audio" and not Path(cmd[0]).is_file():
            st.state, st.error = "stopped", None  # not installed (yet): Kokoro runs in-process meanwhile
            return
        if not Path(cmd[0]).is_file() or not cwd.is_dir():
            from .provision import comfy_problem
            st.state, st.error = "failed", ((name == "comfyui" and comfy_problem(s))
                                            or f"not found: {cmd[0]} (set the path in Settings → This PC)")
            return
        if name == "comfyui" and not await _wmi_ok(cmd[0]):
            st.state, st.error = "failed", WMI_HUNG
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
            apply_comfy_url(s)
            want = MODE_ENGINES[mode]
            self.stop_engines(set(self.engines) - set(want))  # e.g. Claude mode: Ollama would only hold RAM
            if settings_store.claude_text(mode) and not want:  # Claude + server: only the CLI to check
                await self.check_claude(s)
            if "comfyui" in want:
                s = await self.find_comfy(s)
            if want:
                # new ComfyUI nodes are installed before ComfyUI starts (pip can't replace loaded files)
                await provisioner.install(s, kinds={"node"})
                # the audio engine starts now if installed (it serves whichever voice models are present)
                await asyncio.gather(*(self._start_engine(n, s) for n in want),
                                     *([self.check_claude(s)] if settings_store.claude_text(mode) else []))
                from .provision import missing
                provisioner.start(s, after=lambda: self._start_engine("audio", settings_store.load()),
                                  pending=bool(await missing(s)))
            self.started = True
            return await self.status(s)

    async def find_comfy(self, s: settings_store.Settings) -> settings_store.Settings:
        """The configured ComfyUI isn't there (another PC, ComfyUI Desktop, portable): use one found on this PC
        (a running one first) and remember it in Settings."""
        from . import comfy_detect, provision
        await provision.discover_comfy()
        if not provision.comfy_problem(s):
            return s
        found = await comfy_detect.detect()
        if not found:
            return s
        pick = found[0]
        local = s.local.model_copy(update={"comfy_url": pick.url} if pick.url else
                                   {"comfy_dir": pick.dir, "comfy_python": pick.python})
        s = settings_store.update(settings_store.SettingsUpdate(local=local))
        apply_comfy_url(s)
        await provision.discover_comfy()
        log.info("ComfyUI found: %s", pick.url or pick.dir)
        return s

    async def install(self, keys: Optional[list[str]] = None) -> SetupStatus:
        """Settings → Install: missing items of these groups (default: what the mode needs), in the
        background. New ComfyUI nodes need ComfyUI restarted (only when the app started it)."""
        s = settings_store.load()
        from .provision import missing
        todo = await missing(s, keys)
        nodes = any(i[0] == "node" for _, i in todo)

        async def after():
            s2 = settings_store.load()
            if nodes and "comfyui" in self.procs:
                self.stop_engines({"comfyui"})
                await self._start_engine("comfyui", s2)
            if self.started and "audio" in MODE_ENGINES[s2.mode]:
                await self._start_engine("audio", s2)
        if nodes and "comfyui" in self.procs:  # pip can't replace files ComfyUI has loaded
            self.stop_engines({"comfyui"})
        provisioner.start(s, keys=keys, after=after, pending=bool(todo))
        return provisioner.status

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
        if settings_store.on_server(s.mode):
            issues = settings_store.server_issues(s)
            needed = settings_store.required_roles(s.mode)
            used = ({ref.server for r, ref in s.roles.items() if r in needed}
                    | {x.id for x in s.servers if x.video_models})
            issues += [f"{x.label} doesn't answer" for x in s.servers if x.id in used and not servers.get(x.id)]
            if s.mode == "claude_server" and self.claude and self.claude.get("error"):
                issues.append(f"Claude Code: {self.claude['error']}")
        elif self.started:
            used = set(MODE_ENGINES[s.mode])
            issues = [f"{e.name}: {e.error}" for e in self.engines.values()
                      if e.name in used and e.state == "failed" and e.error]
            if settings_store.claude_text(s.mode) and self.claude and self.claude.get("error"):
                issues.append(f"Claude Code: {self.claude['error']}")
        return RuntimeStatus(mode=s.mode, started=self.started, ask_on_start=s.ask_on_start,
                             engines=list(self.engines.values()), servers=servers, issues=issues,
                             claude=self.claude if settings_store.claude_text(s.mode) else None,
                             setup=provisioner.status)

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
