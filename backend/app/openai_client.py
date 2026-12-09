"""OpenAI-compatible chat client with the same interface as the Ollama client.

Uses Chat Completions with JSON-schema structured output, so it works with OpenAI (ChatGPT models) and
with the user's own inference servers (vLLM, SGLang, LM Studio, llama.cpp …). OpenAI needs an API key
from platform.openai.com; a ChatGPT Plus/Pro subscription alone does not include API access. LAN
servers usually need no key.

Messages may carry Ollama-style `images` (base64); they are sent as image_url parts for vision models.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Optional, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .ollama_client import LLMError

T = TypeVar("T", bound=BaseModel)


def _data_url(b64: str) -> str:
    mime = "image/jpeg" if b64.startswith("/9j/") else "image/webp" if b64.startswith("UklGR") else "image/png"
    return f"data:{mime};base64,{b64}"


def to_openai_message(m: dict) -> dict:
    """Ollama message ({content, images: [b64]}) -> OpenAI message (images first, then the text)."""
    if not m.get("images"):
        return {"role": m["role"], "content": m["content"]}
    parts = [{"type": "image_url", "image_url": {"url": _data_url(b)}} for b in m["images"]]
    return {"role": m["role"], "content": parts + [{"type": "text", "text": m["content"]}]}


class OpenAIChat:
    def __init__(self, api_key: Optional[str], model: str, base_url: str = "https://api.openai.com/v1",
                 timeout: float = 300, name: str = "OpenAI"):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.name = name                # shown in errors ("DGX Spark 1 500: …")
        self._no_temperature = False    # some reasoning models reject custom temperature

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    async def _post(self, client: httpx.AsyncClient, body: dict) -> httpx.Response:
        try:
            return await client.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
        except httpx.HTTPError as exc:  # offline server, timeout: a readable error the stages already handle
            raise RuntimeError(f"{self.name} unreachable ({self.base_url}): {type(exc).__name__} {exc}"[:500]) from exc

    async def chat_json(self, messages: list[dict], schema: type[T], *, temperature: float = 0.8,
                        **_ignored) -> tuple[T, str]:
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", schema.__name__)
        body = {
            "model": self.model,
            "messages": [to_openai_message(m) for m in messages],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": name, "schema": schema.model_json_schema(), "strict": False}},
        }
        if not self._no_temperature:
            body["temperature"] = temperature
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await self._post(client, body)
            if r.status_code == 400 and "temperature" in r.text and "temperature" in body:
                self._no_temperature = True
                body.pop("temperature")
                r = await self._post(client, body)
        if r.status_code != 200:
            raise RuntimeError(f"{self.name} {r.status_code}: {_error_text(r)}")
        choice = r.json()["choices"][0]
        raw = choice["message"].get("content") or ""
        if choice.get("finish_reason") == "length":
            raise LLMError("response was cut off (max tokens)")
        try:
            return schema.model_validate(json.loads(raw)), raw
        except (json.JSONDecodeError, ValidationError) as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}"[:1500]) from exc

    async def list_models(self, chat_only: Optional[bool] = None) -> list[str]:
        """Model ids; on api.openai.com only the chat models (servers list everything they serve)."""
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                r = await client.get(f"{self.base_url}/models", headers=self._headers())
        except httpx.HTTPError as exc:
            raise RuntimeError(f"{self.name} unreachable ({self.base_url}): {type(exc).__name__} {exc}"[:500]) from exc
        if r.status_code != 200:
            raise RuntimeError(f"{self.name} {r.status_code}: {_error_text(r)}")
        data = r.json().get("data", [])
        if isinstance(data, dict):  # ACE-Step's API server: {"data": {"models": [{"name": …}]}}
            data = [{"id": m["name"]} for m in data.get("models", [])]
        ids = [m["id"] for m in data]
        if chat_only is None:
            chat_only = "api.openai.com" in self.base_url
        if not chat_only:
            return ids
        chat = [i for i in ids if re.match(r"^(gpt-|o\d|chatgpt-)", i)
                and not re.search(r"(audio|realtime|transcribe|tts|image|search|embedding|instruct)", i)]
        return sorted(chat or ids)

    async def answers_chat(self, model: str) -> bool:
        """One-token chat request: True if `model` is a chat model (video/image models reject it)."""
        body = {"model": model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 1}
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                r = await client.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
        except httpx.HTTPError:
            return False
        return r.status_code == 200

    async def probe(self) -> list[dict]:
        """[{id, chat}] for every model the server lists (chat probes run in parallel)."""
        ids = await self.list_models(chat_only=False)
        chat = await asyncio.gather(*(self.answers_chat(i) for i in ids[:16]))
        return [{"id": i, "chat": bool(c)} for i, c in zip(ids, list(chat) + [False] * len(ids))]

    async def unload(self) -> None:  # parity with Ollama
        pass


def _error_text(r: httpx.Response) -> str:
    try:
        d = r.json()
        err = d.get("error") or d.get("detail") or d
        return (err.get("message") if isinstance(err, dict) else str(err))[:400]
    except Exception:
        return r.text[:400]
