"""OpenAI (ChatGPT models) script writer with the same interface as the Ollama client.

Uses Chat Completions with JSON-schema structured output, so it also works with other
OpenAI-compatible endpoints. Needs an API key from platform.openai.com; a ChatGPT
Plus/Pro subscription alone does not include API access.
"""
from __future__ import annotations

import json
import re
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .ollama_client import LLMError

T = TypeVar("T", bound=BaseModel)


class OpenAIChat:
    def __init__(self, api_key: str, model: str, base_url: str = "https://api.openai.com/v1", timeout: float = 300):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._no_temperature = False  # some reasoning models reject custom temperature

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"}

    async def chat_json(self, messages: list[dict], schema: type[T], *, temperature: float = 0.8,
                        **_ignored) -> tuple[T, str]:
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", schema.__name__)
        body = {
            "model": self.model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": name, "schema": schema.model_json_schema(), "strict": False}},
        }
        if not self._no_temperature:
            body["temperature"] = temperature
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
            if r.status_code == 400 and "temperature" in r.text and "temperature" in body:
                self._no_temperature = True
                body.pop("temperature")
                r = await client.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
        if r.status_code != 200:
            raise RuntimeError(f"OpenAI {r.status_code}: {_error_text(r)}")
        choice = r.json()["choices"][0]
        raw = choice["message"].get("content") or ""
        if choice.get("finish_reason") == "length":
            raise LLMError("response was cut off (max tokens)")
        try:
            return schema.model_validate(json.loads(raw)), raw
        except (json.JSONDecodeError, ValidationError) as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}"[:1500]) from exc

    async def list_models(self) -> list[str]:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(f"{self.base_url}/models", headers=self._headers())
        if r.status_code != 200:
            raise RuntimeError(f"OpenAI {r.status_code}: {_error_text(r)}")
        ids = [m["id"] for m in r.json().get("data", [])]
        chat = [i for i in ids if re.match(r"^(gpt-|o\d|chatgpt-)", i)
                and not re.search(r"(audio|realtime|transcribe|tts|image|search|embedding|instruct)", i)]
        return sorted(chat or ids)

    async def unload(self) -> None:  # parity with Ollama
        pass


def _error_text(r: httpx.Response) -> str:
    try:
        return r.json()["error"]["message"][:400]
    except Exception:
        return r.text[:400]
