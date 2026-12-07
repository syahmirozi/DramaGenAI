"""Which LLM does what, from Settings: the script writer (also visual tags) and the keyframe checker.

Local Ollama is the default for both; OpenAI and the user's inference servers (vLLM etc.) are options.
"""
from __future__ import annotations

from typing import Optional, Union

from . import config, settings_store
from .ollama_client import Ollama
from .openai_client import OpenAIChat

SERVER_TIMEOUT_S = 900  # a big model on a server can take minutes for a long shot list

LLM = Union[Ollama, OpenAIChat]


def server_chat(srv: settings_store.InferenceServer, model: str) -> OpenAIChat:
    return OpenAIChat(srv.api_key, model, srv.base_url, timeout=SERVER_TIMEOUT_S, name=srv.label)


def script_llm(s: Optional[settings_store.Settings] = None) -> LLM:
    s = s or settings_store.load()
    if s.script_provider == "openai":
        key = s.effective_key()
        if not key:
            raise ValueError("OpenAI is selected for scripts but no API key is set (Settings)")
        return OpenAIChat(key, s.openai_model, s.openai_base_url)
    if s.script_provider == "server":
        srv = s.server(s.script_server)
        if not (srv and s.script_model):
            raise ValueError("an inference server is selected for scripts but it or its model is missing (Settings)")
        return server_chat(srv, s.script_model)
    return Ollama()


def ollama_needed(s: settings_store.Settings) -> bool:
    """Does any setting use the local Ollama? If not, its service can stay stopped (ollama_service)."""
    return s.script_provider == "ollama" or s.qc_provider == "ollama"


async def free_local(s: Optional[settings_store.Settings] = None) -> None:
    """Before ComfyUI work: unload the Ollama models the settings use (nothing when Ollama isn't used)."""
    s = s or settings_store.load()
    if s.script_provider == "ollama":
        await Ollama().unload()
    if s.qc_provider == "ollama":
        await Ollama(model=config.VISION_MODEL).unload()


def vision_llm(s: Optional[settings_store.Settings] = None) -> LLM:
    s = s or settings_store.load()
    if s.qc_provider == "server":
        srv = s.server(s.qc_server)
        if srv and s.qc_model:
            return server_chat(srv, s.qc_model)
    return Ollama(model=config.VISION_MODEL)
