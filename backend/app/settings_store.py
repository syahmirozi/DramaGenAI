"""App-wide settings (which LLM writes scripts), stored in data/settings.json next to projects.

The OpenAI key never leaves the backend: the API only ever returns a masked hint.
OPENAI_API_KEY in the environment is used when no key is saved.
"""
from __future__ import annotations

import json
import os
from typing import Literal, Optional

from pydantic import BaseModel

from . import config

SETTINGS_PATH = config.ROOT / "data" / "settings.json"

Provider = Literal["ollama", "openai"]


class Settings(BaseModel):
    script_provider: Provider = "ollama"
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible endpoint works

    def effective_key(self) -> Optional[str]:
        return self.openai_api_key or os.environ.get("OPENAI_API_KEY")


class SettingsPublic(BaseModel):
    script_provider: Provider
    openai_model: str
    openai_base_url: str
    openai_key_set: bool
    openai_key_hint: Optional[str]
    openai_key_from_env: bool


class SettingsUpdate(BaseModel):
    script_provider: Optional[Provider] = None
    openai_api_key: Optional[str] = None   # "" clears the saved key
    openai_model: Optional[str] = None
    openai_base_url: Optional[str] = None


def load() -> Settings:
    if SETTINGS_PATH.exists():
        return Settings.model_validate_json(SETTINGS_PATH.read_text(encoding="utf-8"))
    return Settings()


def save(s: Settings) -> Settings:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(s.model_dump(), indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)
    return s


def update(u: SettingsUpdate) -> Settings:
    s = load()
    data = u.model_dump(exclude_none=True)
    if "openai_api_key" in data:
        data["openai_api_key"] = data["openai_api_key"].strip() or None
    if "openai_base_url" in data:
        data["openai_base_url"] = data["openai_base_url"].strip().rstrip("/") or Settings().openai_base_url
    return save(s.model_copy(update=data))


def public(s: Settings) -> SettingsPublic:
    key = s.effective_key()
    return SettingsPublic(
        script_provider=s.script_provider, openai_model=s.openai_model, openai_base_url=s.openai_base_url,
        openai_key_set=bool(key), openai_key_hint=f"…{key[-4:]}" if key else None,
        openai_key_from_env=bool(key) and not s.openai_api_key,
    )
