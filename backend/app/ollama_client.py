"""Minimal async Ollama client with JSON-schema structured output."""
from __future__ import annotations

import json
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from . import config

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


async def free_comfy() -> None:
    """Ask ComfyUI to drop its models from VRAM (no-op if it isn't running)."""
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            await c.post(f"{config.COMFY_URL}/free", json={"unload_models": True, "free_memory": True})
    except httpx.HTTPError:
        pass


class Ollama:
    def __init__(self, url: str = config.OLLAMA_URL, model: str = config.SCRIPT_MODEL, timeout: float = 600):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout

    async def chat_json(self, messages: list[dict], schema: type[T], *, temperature: float = 0.8,
                        keep_alive: str | int = "10m", num_ctx: int = 8192) -> tuple[T, str]:
        """Ask for output matching `schema`. Returns (parsed, raw text). Raises LLMError on bad output."""
        body = {
            "model": self.model,
            "messages": messages,
            "format": schema.model_json_schema(),
            "stream": False,
            "keep_alive": keep_alive,
            "options": {"temperature": temperature, "num_ctx": num_ctx},
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.post(f"{self.url}/api/chat", json=body)
            if r.status_code >= 500:
                # usually "not enough VRAM": ComfyUI is holding models. Free them and retry once.
                await free_comfy()
                r = await client.post(f"{self.url}/api/chat", json=body)
            if r.status_code != 200:
                raise RuntimeError(f"Ollama {r.status_code}: {r.text[:500]}")
        raw = r.json()["message"]["content"]
        try:
            return schema.model_validate(json.loads(raw)), raw
        except (json.JSONDecodeError, ValidationError) as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}"[:1500]) from exc

    async def unload(self) -> None:
        """Free VRAM before ComfyUI jobs (no-op when Ollama isn't running)."""
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                await client.post(f"{self.url}/api/generate", json={"model": self.model, "keep_alive": 0})
        except httpx.HTTPError:
            pass
