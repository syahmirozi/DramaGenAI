"""App-wide settings (which LLM writes scripts), stored in data/settings.json next to projects.

The OpenAI key never leaves the backend: the API only ever returns a masked hint.
OPENAI_API_KEY in the environment is used when no key is saved.
"""
from __future__ import annotations

import json
import os
from typing import Literal, Optional

from pydantic import BaseModel, Field

from . import config
from .schemas import CloudVideoModel

SETTINGS_PATH = config.ROOT / "data" / "settings.json"

Provider = Literal["ollama", "openai"]
CloudProvider = Literal["fal", "replicate"]
CLOUD_ENV = {"fal": "FAL_KEY", "replicate": "REPLICATE_API_TOKEN"}  # used when no key is saved


class Settings(BaseModel):
    script_provider: Provider = "ollama"
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible endpoint works
    fal_api_key: Optional[str] = None
    replicate_api_token: Optional[str] = None
    cloud_budget_usd: float = 5.0          # a cloud clips job whose estimate is above this won't start
    custom_video_models: list[CloudVideoModel] = Field(default_factory=list)

    def effective_key(self) -> Optional[str]:
        return self.openai_api_key or os.environ.get("OPENAI_API_KEY")

    def cloud_key(self, provider: CloudProvider) -> Optional[str]:
        saved = self.fal_api_key if provider == "fal" else self.replicate_api_token
        return saved or os.environ.get(CLOUD_ENV[provider])


class CloudKeyPublic(BaseModel):
    set: bool
    hint: Optional[str]
    from_env: bool


class SettingsPublic(BaseModel):
    script_provider: Provider
    openai_model: str
    openai_base_url: str
    openai_key_set: bool
    openai_key_hint: Optional[str]
    openai_key_from_env: bool
    cloud_keys: dict[str, CloudKeyPublic] = Field(default_factory=dict)
    cloud_budget_usd: float = 5.0
    custom_video_models: list[CloudVideoModel] = Field(default_factory=list)


class SettingsUpdate(BaseModel):
    script_provider: Optional[Provider] = None
    openai_api_key: Optional[str] = None   # "" clears the saved key
    openai_model: Optional[str] = None
    openai_base_url: Optional[str] = None
    fal_api_key: Optional[str] = None      # "" clears
    replicate_api_token: Optional[str] = None
    cloud_budget_usd: Optional[float] = Field(None, ge=0, le=1000)
    custom_video_models: Optional[list[CloudVideoModel]] = None  # replaces the whole list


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
    for k in ("openai_api_key", "fal_api_key", "replicate_api_token"):
        if k in data:
            data[k] = data[k].strip() or None
    if u.custom_video_models is not None:  # keep them as models, not the dumped dicts
        data["custom_video_models"] = u.custom_video_models
    if "openai_base_url" in data:
        data["openai_base_url"] = data["openai_base_url"].strip().rstrip("/") or Settings().openai_base_url
    return save(s.model_copy(update=data))


def public(s: Settings) -> SettingsPublic:
    key = s.effective_key()
    return SettingsPublic(
        script_provider=s.script_provider, openai_model=s.openai_model, openai_base_url=s.openai_base_url,
        openai_key_set=bool(key), openai_key_hint=f"…{key[-4:]}" if key else None,
        openai_key_from_env=bool(key) and not s.openai_api_key,
        cloud_keys={p: _key_public(s.cloud_key(p), p == "fal" and bool(s.fal_api_key)
                                   or p == "replicate" and bool(s.replicate_api_token)) for p in CLOUD_ENV},
        cloud_budget_usd=s.cloud_budget_usd, custom_video_models=s.custom_video_models,
    )


def _key_public(key: Optional[str], saved: bool) -> CloudKeyPublic:
    return CloudKeyPublic(set=bool(key), hint=f"…{key[-4:]}" if key else None, from_env=bool(key) and not saved)
