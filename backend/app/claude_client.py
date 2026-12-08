"""Claude Code CLI as an LLM, with the same chat_json interface as the Ollama / OpenAI clients.

Runs `claude -p` once per request with the user's own Claude login (subscription or API key; nothing is
stored here): no tools, no settings/CLAUDE.md, no saved session, structured output via --json-schema.
Messages go in as one stream-json user turn, so Ollama-style `images` (base64) work for the keyframe
check. Earlier turns of a retry (assistant answer + feedback) are folded into that one turn.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional, TypeVar

from pydantic import BaseModel, ValidationError

from . import config
from .ollama_client import LLMError

T = TypeVar("T", bound=BaseModel)

TIMEOUT_S = 900        # a long shot list on a big model can take minutes
WORKDIR = "claude_cwd"  # empty folder under data/: no project CLAUDE.md is picked up
# set when the app itself runs inside a Claude Code session; the child must not think it is nested
_STRIP_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT")


def find_exe(path: Optional[str] = None) -> Optional[str]:
    """The claude executable: the configured path, else PATH, else the default install folder."""
    if path and Path(path).is_file():
        return path
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home() / ".local" / "bin" / ("claude.exe" if sys.platform == "win32" else "claude")
    return str(home) if home.is_file() else None


def _media_type(b64: str) -> str:
    return "image/jpeg" if b64.startswith("/9j/") else "image/webp" if b64.startswith("UklGR") else "image/png"


def to_turn(messages: list[dict]) -> tuple[str, dict]:
    """(system prompt, one stream-json user message). Retries become a transcript in the user text."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [m for m in messages if m["role"] != "system"]
    if len(rest) == 1:
        text = rest[0]["content"]
    else:
        parts = []
        for m in rest:
            who = "Your previous answer" if m["role"] == "assistant" else "Request"
            parts.append(f"## {who}\n{m['content']}")
        text = "\n\n".join(parts) + "\n\nAnswer the last request."
    content = [{"type": "image", "source": {"type": "base64", "media_type": _media_type(b), "data": b}}
               for m in rest for b in m.get("images") or []]
    content.append({"type": "text", "text": text})
    return system, {"type": "user", "message": {"role": "user", "content": content}}


def _env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in _STRIP_ENV}


def _workdir() -> Path:
    d = config.DATA_DIR / WORKDIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def _run(cmd: list[str], stdin: str, timeout: float) -> subprocess.CompletedProcess:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.run(cmd, input=stdin.encode("utf-8"), capture_output=True, timeout=timeout,
                          cwd=_workdir(), env=_env(), creationflags=flags)


class ClaudeCli:
    def __init__(self, model: str = "sonnet", exe: Optional[str] = None, effort: Optional[str] = None,
                 timeout: float = TIMEOUT_S):
        self.model = model
        self.exe = exe
        self.effort = effort
        self.timeout = timeout
        self.name = "Claude Code"
        self.cost_usd = 0.0   # what the CLI reports (list price; a subscription isn't billed per call)

    def _cmd(self, system: str, schema: dict) -> list[str]:
        exe = find_exe(self.exe)
        if not exe:
            raise RuntimeError("Claude Code CLI not found: install it or set its path in Settings")
        cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--tools", "", "--setting-sources", "", "--no-session-persistence",
               "--model", self.model, "--json-schema", json.dumps(schema, separators=(",", ":"))]
        if system:
            cmd += ["--system-prompt", system]
        if self.effort:
            cmd += ["--effort", self.effort]
        return cmd

    async def chat_json(self, messages: list[dict], schema: type[T], **_ignored) -> tuple[T, str]:
        """Ask for output matching `schema`. Returns (parsed, raw JSON text). Raises LLMError on bad output.
        Temperature and Ollama options are ignored (the CLI has none)."""
        system, turn = to_turn(messages)
        cmd = self._cmd(system, schema.model_json_schema())
        try:
            p = await asyncio.to_thread(_run, cmd, json.dumps(turn) + "\n", self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Claude Code didn't answer within {self.timeout:.0f}s") from exc
        result = parse_result(p.stdout.decode("utf-8", "replace"))
        if result is None:
            err = (p.stderr.decode("utf-8", "replace") or p.stdout.decode("utf-8", "replace")).strip()
            raise RuntimeError(f"Claude Code exited with code {p.returncode}: {err[-400:] or 'no output'}")
        self.cost_usd += result.get("total_cost_usd") or 0
        if result.get("is_error"):
            raise RuntimeError(f"Claude Code: {str(result.get('result') or result.get('subtype'))[:400]}")
        data = result.get("structured_output")
        raw = json.dumps(data) if data is not None else (result.get("result") or "")
        try:
            return schema.model_validate(data if data is not None else json.loads(raw)), raw
        except (json.JSONDecodeError, ValidationError) as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}"[:1500]) from exc

    async def unload(self) -> None:  # parity with Ollama
        pass


def parse_result(stdout: str) -> Optional[dict]:
    """The final `result` event of a stream-json run (None if the CLI died before it)."""
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "result":
            return ev
    return None


async def status(exe: Optional[str] = None) -> dict:
    """{found, logged_in, method, version, error} for Settings and the startup check (no account details)."""
    path = find_exe(exe)
    if not path:
        return {"found": False, "logged_in": False, "error": "Claude Code CLI not found"}

    def run(*args: str) -> subprocess.CompletedProcess:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        return subprocess.run([path, *args], capture_output=True, timeout=30, env=_env(), creationflags=flags)

    try:
        ver, auth = await asyncio.gather(asyncio.to_thread(run, "--version"),
                                         asyncio.to_thread(run, "auth", "status", "--json"))
        info = json.loads(auth.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return {"found": True, "logged_in": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
    logged = bool(info.get("loggedIn"))
    return {"found": True, "logged_in": logged, "method": info.get("authMethod"),
            "version": ver.stdout.decode("utf-8", "replace").strip().split(" ")[0],
            "error": None if logged else "not logged in: run `claude` once and sign in (/login)"}
