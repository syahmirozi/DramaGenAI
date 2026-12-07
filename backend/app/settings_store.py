"""App-wide settings (which LLM writes scripts and checks keyframes, cloud keys, inference servers),
stored in data/settings.json next to projects.

Keys never leave the backend: the API only ever returns a masked hint.
OPENAI_API_KEY in the environment is used when no key is saved.

Inference servers are the user's own OpenAI-compatible endpoints (vLLM, vLLM-Omni, SGLang, LM Studio,
llama.cpp …), e.g. DGX Sparks on the LAN. Each can write scripts (chat model), check keyframes (vision
model) and render clips (video model on /v1/videos).
"""
from __future__ import annotations

import json
import os
import re
from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from . import config
from .schemas import CloudVideoModel

SETTINGS_PATH = config.ROOT / "data" / "settings.json"

Provider = Literal["ollama", "openai", "server"]
QCProvider = Literal["ollama", "server"]
CloudProvider = Literal["fal", "replicate"]
CLOUD_ENV = {"fal": "FAL_KEY", "replicate": "REPLICATE_API_TOKEN"}  # used when no key is saved


class InferenceServer(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]{1,24}$")
    label: str
    base_url: str                                    # OpenAI-compatible root, e.g. http://192.168.0.201:8000/v1
    api_key: Optional[str] = None                    # LAN servers usually have none
    models: list[str] = Field(default_factory=list)          # from the last connection test
    chat_models: list[str] = Field(default_factory=list)     # the ones that answered a chat request
    video_models: list[str] = Field(default_factory=list)    # enabled as video modes (cloud_video.server_models)


class Settings(BaseModel):
    script_provider: Provider = "ollama"
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible endpoint works
    script_server: Optional[str] = None    # script_provider "server": server id + model
    script_model: Optional[str] = None
    qc_provider: QCProvider = "ollama"     # keyframe check: local qwen2.5vl or a vision model on a server
    qc_server: Optional[str] = None
    qc_model: Optional[str] = None
    servers: list[InferenceServer] = Field(default_factory=list)
    fal_api_key: Optional[str] = None
    replicate_api_token: Optional[str] = None
    cloud_budget_usd: float = 5.0          # a cloud clips job whose estimate is above this won't start
    custom_video_models: list[CloudVideoModel] = Field(default_factory=list)

    def effective_key(self) -> Optional[str]:
        return self.openai_api_key or os.environ.get("OPENAI_API_KEY")

    def cloud_key(self, provider: CloudProvider) -> Optional[str]:
        saved = self.fal_api_key if provider == "fal" else self.replicate_api_token
        return saved or os.environ.get(CLOUD_ENV[provider])

    def server(self, sid: Optional[str]) -> Optional[InferenceServer]:
        return next((x for x in self.servers if x.id == sid), None)


class CloudKeyPublic(BaseModel):
    set: bool
    hint: Optional[str]
    from_env: bool


class ServerPublic(BaseModel):
    id: str
    label: str
    base_url: str
    key_set: bool
    key_hint: Optional[str]
    models: list[str]
    chat_models: list[str]
    video_models: list[str]


class SettingsPublic(BaseModel):
    script_provider: Provider
    openai_model: str
    openai_base_url: str
    openai_key_set: bool
    openai_key_hint: Optional[str]
    openai_key_from_env: bool
    script_server: Optional[str] = None
    script_model: Optional[str] = None
    qc_provider: QCProvider = "ollama"
    qc_server: Optional[str] = None
    qc_model: Optional[str] = None
    servers: list[ServerPublic] = Field(default_factory=list)
    cloud_keys: dict[str, CloudKeyPublic] = Field(default_factory=dict)
    cloud_budget_usd: float = 5.0
    custom_video_models: list[CloudVideoModel] = Field(default_factory=list)


class ServerUpdate(BaseModel):
    id: Optional[str] = None               # None = new server (id made from the label)
    label: str
    base_url: str
    api_key: Optional[str] = None          # None keeps the saved key, "" clears
    models: Optional[list[str]] = None     # None keeps what the last test found
    chat_models: Optional[list[str]] = None
    video_models: Optional[list[str]] = None


class SettingsUpdate(BaseModel):
    script_provider: Optional[Provider] = None
    openai_api_key: Optional[str] = None   # "" clears the saved key
    openai_model: Optional[str] = None
    openai_base_url: Optional[str] = None
    script_server: Optional[str] = None
    script_model: Optional[str] = None
    qc_provider: Optional[QCProvider] = None
    qc_server: Optional[str] = None
    qc_model: Optional[str] = None
    servers: Optional[list[ServerUpdate]] = None  # replaces the whole list (order kept)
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


def normalize_url(url: str) -> str:
    """'192.168.0.201:8000' -> 'http://192.168.0.201:8000/v1' (scheme and /v1 added when missing)."""
    url = url.strip().rstrip("/")
    if not re.match(r"^https?://", url, re.I):
        url = "http://" + url
    if not urlparse(url).path:
        url += "/v1"
    return url


def _merge_servers(old: list[InferenceServer], new: list[ServerUpdate]) -> list[InferenceServer]:
    by_id = {x.id: x for x in old}
    out: list[InferenceServer] = []
    for u in new:
        sid = u.id
        if not sid:
            base = re.sub(r"[^a-z0-9]+", "_", u.label.lower()).strip("_")[:20] or "server"
            taken = {x.id for x in out} | set(by_id)
            sid, n = base, 2
            while sid in taken:
                sid, n = f"{base}_{n}", n + 1
        prev = by_id.get(sid)
        key = (prev.api_key if prev else None) if u.api_key is None else (u.api_key.strip() or None)
        keep = lambda field: getattr(u, field) if getattr(u, field) is not None else (getattr(prev, field) if prev else [])
        out.append(InferenceServer(id=sid, label=u.label.strip() or sid, base_url=normalize_url(u.base_url),
                                   api_key=key, models=keep("models"), chat_models=keep("chat_models"),
                                   video_models=keep("video_models")))
    if len({x.id for x in out}) != len(out):
        raise ValueError("two servers have the same id")
    return out


def check(s: Settings) -> None:
    """Raise ValueError when a selected provider can't work."""
    if s.script_provider == "openai" and not s.effective_key():
        raise ValueError("add an OpenAI API key before switching scripts to OpenAI")
    for role, sid, model in (("scripts", s.script_server, s.script_model), ("the keyframe check", s.qc_server, s.qc_model)):
        if (s.script_provider if role == "scripts" else s.qc_provider) != "server":
            continue
        srv = s.server(sid)
        if not (srv and model):
            raise ValueError(f"pick an inference server and its model for {role}")
        if srv.models and model not in srv.models:  # known model list (from the last test)
            raise ValueError(f"{srv.label} doesn't serve {model!r}; test it again or pick another model")


def update(u: SettingsUpdate) -> Settings:
    s = load()
    data = u.model_dump(exclude_none=True, exclude={"servers"})
    for k in ("openai_api_key", "fal_api_key", "replicate_api_token"):
        if k in data:
            data[k] = data[k].strip() or None
    if u.custom_video_models is not None:  # keep them as models, not the dumped dicts
        data["custom_video_models"] = u.custom_video_models
    if "openai_base_url" in data:
        data["openai_base_url"] = data["openai_base_url"].strip().rstrip("/") or Settings().openai_base_url
    if u.servers is not None:
        data["servers"] = _merge_servers(s.servers, u.servers)
    s = s.model_copy(update=data)
    if u.servers is not None:  # a removed server can't stay selected: fall back to the local models
        if s.script_provider == "server" and not s.server(s.script_server):
            s.script_provider = "ollama"
        if s.qc_provider == "server" and not s.server(s.qc_server):
            s.qc_provider = "ollama"
    check(s)
    return save(s)


def describe_llm(s: Settings, role: Literal["script", "qc"]) -> dict:
    """{provider, model} for display (Analytics, health); never includes a key."""
    if role == "script":
        if s.script_provider == "openai":
            return {"provider": "openai", "model": s.openai_model}
        if s.script_provider == "server" and (srv := s.server(s.script_server)):
            return {"provider": srv.label, "model": s.script_model or ""}
        return {"provider": "ollama", "model": config.SCRIPT_MODEL}
    if s.qc_provider == "server" and (srv := s.server(s.qc_server)):
        return {"provider": srv.label, "model": s.qc_model or ""}
    return {"provider": "ollama", "model": config.VISION_MODEL}


def public(s: Settings) -> SettingsPublic:
    key = s.effective_key()
    return SettingsPublic(
        script_provider=s.script_provider, openai_model=s.openai_model, openai_base_url=s.openai_base_url,
        openai_key_set=bool(key), openai_key_hint=f"…{key[-4:]}" if key else None,
        openai_key_from_env=bool(key) and not s.openai_api_key,
        script_server=s.script_server, script_model=s.script_model,
        qc_provider=s.qc_provider, qc_server=s.qc_server, qc_model=s.qc_model,
        servers=[ServerPublic(id=x.id, label=x.label, base_url=x.base_url, key_set=bool(x.api_key),
                              key_hint=f"…{x.api_key[-4:]}" if x.api_key else None, models=x.models,
                              chat_models=x.chat_models, video_models=x.video_models) for x in s.servers],
        cloud_keys={p: _key_public(s.cloud_key(p), p == "fal" and bool(s.fal_api_key)
                                   or p == "replicate" and bool(s.replicate_api_token)) for p in CLOUD_ENV},
        cloud_budget_usd=s.cloud_budget_usd, custom_video_models=s.custom_video_models,
    )


def _key_public(key: Optional[str], saved: bool) -> CloudKeyPublic:
    return CloudKeyPublic(set=bool(key), hint=f"…{key[-4:]}" if key else None, from_env=bool(key) and not saved)
