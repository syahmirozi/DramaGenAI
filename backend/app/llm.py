"""Which LLM does what, from the app's mode (settings_store): the script writer (also visual tags) and the
keyframe checker. Local mode = Ollama on this PC; server mode = the role's model on an inference server;
Claude mode = the Claude Code CLI (both jobs, it reads images too).
"""
from __future__ import annotations

from typing import Optional, Union

from . import config, settings_store
from .claude_client import ClaudeCli
from .ollama_client import Ollama
from .openai_client import OpenAIChat

SERVER_TIMEOUT_S = 900  # a big model on a server can take minutes for a long shot list

LLM = Union[Ollama, OpenAIChat, ClaudeCli]


class NotConfigured(ValueError):
    pass


def server_chat(srv: settings_store.InferenceServer, model: str) -> OpenAIChat:
    return OpenAIChat(srv.api_key, model, srv.url_for(model), timeout=SERVER_TIMEOUT_S, name=srv.label)


def server_role(role: settings_store.Role, s: Optional[settings_store.Settings] = None):
    """(server, model) for a role in server mode, or NotConfigured with what to do."""
    s = s or settings_store.load()
    r = s.role(role)
    if not r:
        raise NotConfigured(f"server mode: choose a server model for {settings_store.ROLE_LABELS[role]} (Settings)")
    return r


def script_llm(s: Optional[settings_store.Settings] = None) -> LLM:
    s = s or settings_store.load()
    if s.mode == "server":
        return server_chat(*server_role("script", s))
    if settings_store.claude_text(s.mode):
        return ClaudeCli(s.claude.model, s.claude.exe, s.claude.effort)
    return Ollama()


def vision_llm(s: Optional[settings_store.Settings] = None) -> LLM:
    s = s or settings_store.load()
    if s.mode == "server":
        return server_chat(*server_role("vision", s))
    if settings_store.claude_text(s.mode):
        return ClaudeCli(s.claude.vision_model, s.claude.exe)
    return Ollama(model=config.VISION_MODEL)


async def free_local(s: Optional[settings_store.Settings] = None) -> None:
    """Before ComfyUI work: unload Qwen3-TTS from the audio engine (local + Claude mode) and the Ollama models
    (local mode). Nothing runs on this PC in server mode."""
    s = s or settings_store.load()
    if settings_store.on_pc(s.mode):
        from . import audio_engine  # late: audio_engine -> runtime -> provision
        await audio_engine.free()
    if s.mode == "local":
        await Ollama().unload()
        await Ollama(model=config.VISION_MODEL).unload()
