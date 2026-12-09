"""What the inference servers still need for the chosen mode, and how to get it there.

vLLM / vLLM-Omni can't download or load a model through its HTTP API: each model is its own
`vllm serve … --omni` process, started on the server. So the app can't install server models; it lists
each job the mode needs, whether a tested server already serves a fitting model (then: pick it), and the
serve command to run on the server otherwise. Commands come from the vLLM-Omni docs (2026-12); the
Qwen-Image-Edit one isn't documented there yet and says so. Music is ACE-Step 1.5's own API server (not vLLM).
"""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from . import settings_store
from .settings_store import ROLE_LABELS, Settings

TTS_OVERRIDES = """--stage-overrides '{"0":{"enforce_eager":true},"1":{"enforce_eager":true}}'"""


class Suggestion(BaseModel):
    model: str
    note: str = ""
    command: str
    documented: bool = True        # the serve command is in the vLLM-Omni docs


class Need(BaseModel):
    role: str                      # script | vision | image | tts | voice | video
    label: str
    required: bool
    state: Literal["ok", "pick", "missing", "stale"]
    assigned: Optional[str] = None # "Server · model" when set
    candidates: list[str] = Field(default_factory=list)   # models a tested server lists that fit this job
    suggestions: list[Suggestion] = Field(default_factory=list)


CATALOG: dict[str, list[Suggestion]] = {
    "script": [Suggestion(model="Qwen/Qwen3-32B", note="any chat model works; bigger writes better",
                          command="vllm serve Qwen/Qwen3-32B --port 8003")],
    "vision": [Suggestion(model="Qwen/Qwen2.5-VL-32B-Instruct", note="a vision chat model checks keyframes",
                          command="vllm serve Qwen/Qwen2.5-VL-32B-Instruct --port 8004")],
    "image": [
        Suggestion(model="Qwen/Qwen-Image-Edit-2511", note="reference editing: keeps characters from their sheets",
                   command="vllm serve Qwen/Qwen-Image-Edit-2511 --omni --port 8002", documented=False),
        Suggestion(model="Qwen/Qwen-Image", note="text-to-image only (no character references)",
                   command="vllm serve Qwen/Qwen-Image --omni --port 8002"),
    ],
    "tts": [
        Suggestion(model="bosonai/higgs-tts-3-4b", note="best emotion (tags); creator licence: credit Boson AI",
                   command="vllm-omni serve bosonai/higgs-tts-3-4b --host 0.0.0.0 --port 8001 --trust-remote-code --omni",
                   documented=False),
        Suggestion(model="Qwen/Qwen3-TTS-12Hz-1.7B-Base", note="clones each character's designed voice; Apache 2.0",
                   command="vllm serve Qwen/Qwen3-TTS-12Hz-1.7B-Base --deploy-config vllm_omni/deploy/qwen3_tts.yaml "
                           f"--omni --port 8001 --trust-remote-code {TTS_OVERRIDES}"),
    ],
    "voice": [Suggestion(model="Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", note="designs one voice per character",
                         command="vllm serve Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign --deploy-config "
                                 f"vllm_omni/deploy/qwen3_tts.yaml --omni --port 8091 --trust-remote-code {TTS_OVERRIDES}")],
    "music": [Suggestion(model="acestep-v15-turbo", note="ACE-Step 1.5 score per episode (~8 GB); its own API server, "
                         "not vLLM. Add the URL as http://<spark>:8005/v1",
                         command="git clone https://github.com/ace-step/ACE-Step-1.5 && cd ACE-Step-1.5 && uv sync && "
                                 "ACESTEP_API_HOST=0.0.0.0 ACESTEP_API_PORT=8005 ACESTEP_INIT_LLM=false "
                                 "uv run python -m acestep.api_server")],
    "video": [Suggestion(model="MiniMaxAI/MiniMax-H3", note="video with sound from references (Ref2VA); already on Spark 1",
                         command="vllm serve MiniMaxAI/MiniMax-H3 --omni --port 8000", documented=False)],
}

# which listed models fit a job (by name: servers don't say what a model does)
FITS = {
    "image": re.compile(r"image|flux|z-image|sdxl|stable-diffusion", re.I),
    "tts": re.compile(r"tts|higgs|speech|voxtral|cosyvoice|chatterbox|fish|voxcpm|omnivoice|gepard", re.I),
    "voice": re.compile(r"voicedesign", re.I),
    "music": re.compile(r"ace-?step|music|song", re.I),
    "vision": re.compile(r"vl\b|vl-|vision|omni|gemma-3|llava|pixtral", re.I),
    "video": re.compile(r"h3|wan|ltx|hunyuan.?video|video|cogvideo", re.I),
}


def _candidates(s: Settings, role: str) -> list[str]:
    out: list[str] = []
    for srv in s.servers:
        pool = srv.chat_models if role in ("script", "vision") else srv.models
        if role == "vision":
            pool = [m for m in srv.chat_models if FITS["vision"].search(m)]
        elif role != "script":
            pool = [m for m in pool if FITS[role].search(m) and m not in srv.chat_models]
            if role == "tts":
                pool = [m for m in pool if not FITS["voice"].search(m)] or pool
        out += [f"{srv.label} · {m}" for m in pool if f"{srv.label} · {m}" not in out]
    return out


def needs(s: Optional[Settings] = None) -> list[Need]:
    """Every server job of the current mode (plus the optional voice design and music) with its state."""
    s = s or settings_store.load()
    if not settings_store.on_server(s.mode):
        return []
    out: list[Need] = []
    required = settings_store.required_roles(s.mode)
    for role in (*required, "voice", "music"):
        got = s.role(role)
        cands = _candidates(s, role)
        if got and (not got[0].models or got[1] in got[0].models):
            state = "ok"
        elif got:
            state = "stale"
        else:
            state = "pick" if cands else "missing"
        out.append(Need(role=role, label=ROLE_LABELS[role], required=role in required, state=state,
                        assigned=f"{got[0].label} · {got[1]}" if got else None, candidates=cands,
                        suggestions=[] if state == "ok" else CATALOG[role]))
    video_on = [f"{x.label} · {m}" for x in s.servers for m in x.video_models]
    vc = _candidates(s, "video")
    out.append(Need(role="video", label="video", required=True,
                    state="ok" if video_on else ("pick" if vc else "missing"),
                    assigned=", ".join(video_on) or None, candidates=vc,
                    suggestions=[] if video_on else CATALOG["video"]))
    return out
