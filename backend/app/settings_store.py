"""App-wide settings, stored in data/settings.json next to projects.

The app runs in one of three modes, chosen when it starts (runtime.py):
- local:  everything on this PC: Ollama (scripts, tags, keyframe check), ComfyUI (sheets, keyframes,
          plates, cover, video), Kokoro (voices). Ollama and ComfyUI run as child processes of the app.
- server: everything on the user's inference servers (vLLM / vLLM-Omni, e.g. DGX Sparks): one
          server + model per role (script, vision, image, tts); video models are switched on per server.
- claude: Claude Code CLI (the user's own login) for every text job and the keyframe check; images,
          video and voices on this PC like local mode (ComfyUI + Kokoro), so Ollama never starts.

Keys never leave the backend: the API only ever returns a masked hint.
"""
from __future__ import annotations

import json
import os
import re
from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field, model_validator

from . import config
from .schemas import CloudVideoModel

SETTINGS_PATH = config.DATA_DIR / "settings.json"

Mode = Literal["local", "server", "claude", "claude_server"]
MODE_LABELS = {"local": "This PC", "server": "Inference server", "claude": "Claude + this PC",
               "claude_server": "Claude + server"}
Role = Literal["script", "vision", "image", "tts", "voice", "music"]
ROLES: tuple[Role, ...] = ("script", "vision", "image", "tts")   # required in server mode
ROLE_LABELS = {"script": "scripts + tags", "vision": "keyframe check", "image": "images", "tts": "voices",
               "voice": "voice design (optional)", "music": "music score (optional)"}
CloudProvider = Literal["fal", "replicate"]
CLOUD_ENV = {"fal": "FAL_KEY", "replicate": "REPLICATE_API_TOKEN"}  # used when no key is saved


class InferenceServer(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]{1,24}$")
    label: str
    base_url: str                                    # OpenAI-compatible root, e.g. http://192.168.0.201:8000/v1
    # more roots on the same machine (vLLM serves one model per port, e.g. :8001 Higgs TTS, :8002 Qwen3-TTS)
    extra_urls: list[str] = Field(default_factory=list)
    model_urls: dict[str, str] = Field(default_factory=dict)  # model -> the URL that serves it (last test)
    api_key: Optional[str] = None                    # LAN servers usually have none
    models: list[str] = Field(default_factory=list)          # from the last connection test
    chat_models: list[str] = Field(default_factory=list)     # the ones that answered a chat request
    video_models: list[str] = Field(default_factory=list)    # enabled as video modes (cloud_video.server_models)
    voices: list[str] = Field(default_factory=list)          # TTS voices the server lists (/audio/voices)

    @property
    def urls(self) -> list[str]:
        return [self.base_url, *[u for u in self.extra_urls if u != self.base_url]]

    def url_for(self, model: str) -> str:
        """The root that serves `model` (found by the last test), else the main URL."""
        return (self.model_urls.get(model) or self.base_url).rstrip("/")


class RoleRef(BaseModel):
    server: str
    model: str


class Voices(BaseModel):
    """Server TTS voices per gender; characters keep their Kokoro voice and map onto these by position."""
    female: list[str] = Field(default_factory=list)
    male: list[str] = Field(default_factory=list)
    narrator: Optional[str] = None


class LocalEngines(BaseModel):
    """Where the local engines live (started by the app in local mode)."""
    ollama_exe: str = str(config.OLLAMA_EXE)
    comfy_dir: str = str(config.COMFY_DIR)
    comfy_python: str = str(config.COMFY_PYTHON)
    # where ComfyUI answers: the app starts it there from comfy_dir, or uses one that already runs
    # (ComfyUI Desktop, portable, another folder): its models/custom_nodes folders are asked from it
    comfy_url: str = config.COMFY_URL
    # images on this PC: SDXL + IPAdapter (fast), or Qwen-Image-Edit-2511 with the sheets/plate as
    # "Picture n" references (the same prompts and reference chains as server mode)
    image_model: Literal["sdxl", "qwen_edit"] = "sdxl"
    # extra local video models to keep installed (None = whichever are on disk); wan5b is always there
    video_sets: Optional[list[str]] = None
    # voices on this PC: Qwen3-TTS (a designed voice per character, cloned per line) or Kokoro's 12 voices
    voice_engine: Literal["qwen3", "kokoro"] = "qwen3"
    music: bool = True                       # ACE-Step score under each episode
    foley: bool = True                       # HunyuanVideo-Foley sound effects from each clip


class ClaudeCode(BaseModel):
    """Claude mode: which CLI and models. The login is the CLI's own (`claude` → /login); no key is kept here."""
    exe: Optional[str] = None                # None = find `claude` on PATH / ~/.local/bin
    model: str = "sonnet"                    # scripts, series, tags (alias or full id)
    vision_model: str = "sonnet"             # keyframe check
    effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]] = None   # None = the CLI default


def on_pc(mode: str) -> bool:
    """Images, video and voices run on this PC (ComfyUI + Kokoro) in local and Claude mode."""
    return mode in ("local", "claude")


def on_server(mode: str) -> bool:
    """Images, video and voices run on the inference servers (server and Claude + server mode)."""
    return mode in ("server", "claude_server")


def claude_text(mode: str) -> bool:
    """Scripts, tags and the keyframe check run on Claude Code (Claude + this PC, Claude + server)."""
    return mode in ("claude", "claude_server")


def ref_images(s: "Settings") -> bool:
    """Images come from a reference-editing model ("Picture n" prompts): the server's, or Qwen-Image-Edit here."""
    return on_server(s.mode) or s.local.image_model == "qwen_edit"


def required_roles(mode: str) -> tuple:
    """Server roles a mode needs (Claude + server: Claude does the text, so only images and voices)."""
    return {"server": ROLES, "claude_server": ("image", "tts")}.get(mode, ())


class Settings(BaseModel):
    mode: Mode = "local"
    ask_on_start: bool = True                # show the local/server choice every launch
    lan_access: bool = True                  # serve the UI on the LAN too (phones); applied on restart
    workspace: Optional[str] = None          # folder for series/episodes (default: projects/ next to the app)
    roles: dict[str, RoleRef] = Field(default_factory=dict)
    voices: Voices = Field(default_factory=Voices)
    local: LocalEngines = Field(default_factory=LocalEngines)
    claude: ClaudeCode = Field(default_factory=ClaudeCode)
    servers: list[InferenceServer] = Field(default_factory=list)
    # kept so a saved key isn't lost; the script writer follows the mode now
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    fal_api_key: Optional[str] = None
    replicate_api_token: Optional[str] = None
    cloud_budget_usd: float = 5.0          # a cloud clips job whose estimate is above this won't start
    custom_video_models: list[CloudVideoModel] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _migrate(cls, d):
        """Older settings picked a server per role (script_server/script_model, qc_server/qc_model)."""
        if isinstance(d, dict) and "roles" not in d:
            roles = {}
            if d.get("script_server") and d.get("script_model"):
                roles["script"] = {"server": d["script_server"], "model": d["script_model"]}
            if d.get("qc_server") and d.get("qc_model"):
                roles["vision"] = {"server": d["qc_server"], "model": d["qc_model"]}
            d = {**d, "roles": roles}
        return d

    def cloud_key(self, provider: CloudProvider) -> Optional[str]:
        saved = self.fal_api_key if provider == "fal" else self.replicate_api_token
        return saved or os.environ.get(CLOUD_ENV[provider])

    def server(self, sid: Optional[str]) -> Optional[InferenceServer]:
        return next((x for x in self.servers if x.id == sid), None)

    def role(self, role: Role) -> Optional[tuple[InferenceServer, str]]:
        """(server, model) for a role, if it is set and the server still exists."""
        ref = self.roles.get(role)
        srv = self.server(ref.server) if ref else None
        return (srv, ref.model) if srv else None


class CloudKeyPublic(BaseModel):
    set: bool
    hint: Optional[str]
    from_env: bool


class ServerPublic(BaseModel):
    id: str
    label: str
    base_url: str
    extra_urls: list[str] = Field(default_factory=list)
    model_urls: dict[str, str] = Field(default_factory=dict)
    key_set: bool
    key_hint: Optional[str]
    models: list[str]
    chat_models: list[str]
    video_models: list[str]
    voices: list[str] = Field(default_factory=list)


class SettingsPublic(BaseModel):
    mode: Mode
    ask_on_start: bool
    lan_access: bool
    workspace: Optional[str] = None
    workspace_active: str = ""             # the folder in use now (a new workspace applies on restart)
    roles: dict[str, RoleRef] = Field(default_factory=dict)
    voices: Voices = Field(default_factory=Voices)
    local: LocalEngines = Field(default_factory=LocalEngines)
    claude: ClaudeCode = Field(default_factory=ClaudeCode)
    servers: list[ServerPublic] = Field(default_factory=list)
    cloud_keys: dict[str, CloudKeyPublic] = Field(default_factory=dict)
    cloud_budget_usd: float = 5.0
    custom_video_models: list[CloudVideoModel] = Field(default_factory=list)


class ServerUpdate(BaseModel):
    id: Optional[str] = None               # None = new server (id made from the label)
    label: str
    base_url: str
    extra_urls: Optional[list[str]] = None # None keeps the saved ones
    api_key: Optional[str] = None          # None keeps the saved key, "" clears
    models: Optional[list[str]] = None     # None keeps what the last test found
    chat_models: Optional[list[str]] = None
    video_models: Optional[list[str]] = None
    voices: Optional[list[str]] = None


class SettingsUpdate(BaseModel):
    mode: Optional[Mode] = None
    ask_on_start: Optional[bool] = None
    lan_access: Optional[bool] = None
    workspace: Optional[str] = None        # "" = back to the default folder
    roles: Optional[dict[Role, Optional[RoleRef]]] = None   # merged per role; null clears one
    voices: Optional[Voices] = None
    local: Optional[LocalEngines] = None
    claude: Optional[ClaudeCode] = None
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

        def keep(field: str) -> list[str]:
            v = getattr(u, field)
            return v if v is not None else (getattr(prev, field) if prev else [])

        extra = prev.extra_urls if (prev and u.extra_urls is None) else (u.extra_urls or [])
        extra = list(dict.fromkeys(normalize_url(x) for x in extra if x.strip()))
        base = normalize_url(u.base_url)
        urls = {base, *extra}
        model_urls = {m: url for m, url in (prev.model_urls if prev else {}).items() if url in urls}
        out.append(InferenceServer(id=sid, label=u.label.strip() or sid, base_url=base,
                                   extra_urls=[x for x in extra if x != base], model_urls=model_urls,
                                   api_key=key, models=keep("models"), chat_models=keep("chat_models"),
                                   video_models=keep("video_models"), voices=keep("voices")))
    if len({x.id for x in out}) != len(out):
        raise ValueError("two servers have the same id")
    return out


def check(s: Settings, roles: Optional[set] = None) -> None:
    """Raise ValueError when a role (default: every role) points at a server that doesn't serve its model."""
    for role, ref in s.roles.items():
        if roles is not None and role not in roles:
            continue
        srv = s.server(ref.server)
        if not srv:
            raise ValueError(f"the server for {ROLE_LABELS.get(role, role)} is not in the list")
        if srv.models and ref.model not in srv.models:
            raise ValueError(f"{srv.label} doesn't serve {ref.model!r}; test it again or pick another model")


def server_issues(s: Settings) -> list[str]:
    """What's missing before server mode (or Claude + server) can run every stage (empty = ready)."""
    roles = required_roles(s.mode) or ROLES
    out = [f"choose a server model for {ROLE_LABELS[r]}" for r in roles if not s.role(r)]
    for r in roles:  # a model the server stopped serving (seen at its last test)
        if (got := s.role(r)) and got[0].models and got[1] not in got[0].models:
            out.append(f"{got[0].label} no longer serves {got[1]!r} ({ROLE_LABELS[r]})")
    if not any(x.video_models for x in s.servers):
        out.append("switch on a video model on a server")
    return out


def update(u: SettingsUpdate) -> Settings:
    s = load()
    data = u.model_dump(exclude_none=True, exclude={"servers", "roles", "voices", "local", "claude",
                                                     "custom_video_models"})
    for k in ("fal_api_key", "replicate_api_token"):
        if k in data:
            data[k] = data[k].strip() or None
    if u.custom_video_models is not None:  # keep them as models, not the dumped dicts
        data["custom_video_models"] = u.custom_video_models
    if "workspace" in data:
        ws = data["workspace"].strip().strip('"')
        if ws and not os.path.isabs(ws):
            raise ValueError(r"the workspace must be a full folder path, e.g. D:\DramaGen")
        data["workspace"] = ws or None
    if u.voices is not None:
        data["voices"] = u.voices
    if u.local is not None:
        data["local"] = u.local
    if u.claude is not None:
        c = u.claude.model_copy(update={"exe": (u.claude.exe or "").strip().strip('"') or None,
                                        "model": u.claude.model.strip() or "sonnet",
                                        "vision_model": u.claude.vision_model.strip() or "sonnet",
                                        "effort": u.claude.effort or None})
        data["claude"] = c
    if u.servers is not None:
        data["servers"] = _merge_servers(s.servers, u.servers)
    s = s.model_copy(update=data)
    if u.roles is not None:
        roles = dict(s.roles)
        for role, ref in u.roles.items():
            if ref is None:
                roles.pop(role, None)
            else:
                roles[role] = ref
        s.roles = roles
    if u.servers is not None:  # a removed server can't stay assigned
        s.roles = {r: ref for r, ref in s.roles.items() if s.server(ref.server)}
    check(s, {r for r, ref in (u.roles or {}).items() if ref is not None})  # only what this update sets
    return save(s)


def describe_llm(s: Settings, role: Literal["script", "qc"]) -> dict:
    """{provider, model} for display (Analytics, health); never includes a key."""
    if claude_text(s.mode):
        return {"provider": "claude", "model": s.claude.model if role == "script" else s.claude.vision_model}
    r = s.role("script" if role == "script" else "vision") if s.mode == "server" else None
    if r:
        return {"provider": r[0].label, "model": r[1]}
    return {"provider": "ollama", "model": config.SCRIPT_MODEL if role == "script" else config.VISION_MODEL}


def public(s: Settings) -> SettingsPublic:
    return SettingsPublic(
        mode=s.mode, ask_on_start=s.ask_on_start, lan_access=s.lan_access, workspace=s.workspace,
        workspace_active=str(config.PROJECTS_DIR), roles=s.roles, voices=s.voices,
        local=s.local, claude=s.claude,
        servers=[ServerPublic(id=x.id, label=x.label, base_url=x.base_url, extra_urls=x.extra_urls,
                              model_urls=x.model_urls, key_set=bool(x.api_key),
                              key_hint=f"…{x.api_key[-4:]}" if x.api_key else None, models=x.models,
                              chat_models=x.chat_models, video_models=x.video_models, voices=x.voices)
                 for x in s.servers],
        cloud_keys={p: _key_public(s.cloud_key(p), p == "fal" and bool(s.fal_api_key)
                                   or p == "replicate" and bool(s.replicate_api_token)) for p in CLOUD_ENV},
        cloud_budget_usd=s.cloud_budget_usd, custom_video_models=s.custom_video_models,
    )


def _key_public(key: Optional[str], saved: bool) -> CloudKeyPublic:
    return CloudKeyPublic(set=bool(key), hint=f"…{key[-4:]}" if key else None, from_env=bool(key) and not saved)
