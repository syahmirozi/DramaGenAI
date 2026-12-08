"""Server mode images and voices on vLLM-Omni (OpenAI-style endpoints); the same image requests run on
Qwen-Image-Edit in ComfyUI when this PC makes the images (Settings → This PC → image model).

- images: POST /images/generations (text only) or /images/edits (multipart, reference images as
  repeated image[]: a reference-capable model such as Qwen-Image-Edit or FLUX.2 keeps faces/outfits).
  Prompts name the references "Picture 1..", in upload order.
- voices: POST /audio/speech -> WAV; GET /audio/voices lists the speakers.
"""
from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Optional

import httpx

from . import config, llm, settings_store, workflows
from .cloud_video import jpeg_bytes

log = logging.getLogger(__name__)
IMAGE_TIMEOUT_S = 900
SPEECH_TIMEOUT_S = 300


class ServerMediaError(RuntimeError):
    pass


def _headers(srv: settings_store.InferenceServer) -> dict:
    return {"Authorization": f"Bearer {srv.api_key}"} if srv.api_key else {}


def _error(r: httpx.Response) -> str:
    try:
        d = r.json()
        err = d.get("error") or d.get("detail") or d
        return str(err.get("message") if isinstance(err, dict) else err)[:500]
    except ValueError:
        return r.text[:500]


def image_model(s: Optional[settings_store.Settings] = None) -> str:
    s = s or settings_store.load()
    if s.mode != "server":
        return f"comfyui:{workflows.QWEN_EDIT_UNET}"
    srv, model = llm.server_role("image", s)
    return f"{srv.label}:{model}"


def max_refs(s: Optional[settings_store.Settings] = None) -> int:
    """How many reference pictures one request takes (Qwen-Image-Edit in ComfyUI: 3)."""
    s = s or settings_store.load()
    return 8 if s.mode == "server" else workflows.QWEN_EDIT_MAX_REFS


async def _local_image(prompt: str, dest: Path, refs: list[Path], size: str, seed: Optional[int],
                       negative: str) -> Path:
    """The same request on this PC: Qwen-Image-Edit-2511 in ComfyUI (local / Claude mode)."""
    from .comfy_client import Comfy
    from .pipeline.common import new_seed
    comfy = Comfy()
    w, h = (int(v) for v in size.split("x"))
    seed = seed if seed is not None else new_seed()
    names = [await comfy.upload(p, f"ref_{seed}_{i}_{p.name}") for i, p in enumerate(refs[:workflows.QWEN_EDIT_MAX_REFS], 1)]
    wf = workflows.qwen_edit(prompt, negative or "blurry, deformed, text, watermark, split screen, collage",
                             seed % 2**31, f"dramagen/qwen_{dest.stem}", names, w, h)
    files = await comfy.run(wf)
    dest.parent.mkdir(parents=True, exist_ok=True)
    await comfy.download(files[0], dest)
    return dest


async def image(prompt: str, dest: Path, *, refs: Optional[list[Path]] = None, size: str = "768x1344",
                seed: Optional[int] = None, negative: str = "", s: Optional[settings_store.Settings] = None) -> Path:
    """Render one image with the server's image model (or Qwen-Image-Edit on this PC) and save it as PNG."""
    s = s or settings_store.load()
    refs = [p for p in refs or [] if p and Path(p).is_file()]
    if s.mode != "server":
        return await _local_image(prompt, dest, [Path(p) for p in refs], size, seed, negative)
    srv, model = llm.server_role("image", s)
    base, who = srv.url_for(model), f"{srv.label} ({model})"
    try:
        async with httpx.AsyncClient(timeout=IMAGE_TIMEOUT_S) as c:
            if refs:
                form = {"prompt": prompt, "model": model, "size": size, "n": "1", "response_format": "b64_json",
                        "output_format": "png"}
                if seed is not None:
                    form["seed"] = str(seed % 2**31)
                if negative:
                    form["negative_prompt"] = negative
                files = [("image[]", (f"ref{i}.jpg", jpeg_bytes(p), "image/jpeg")) for i, p in enumerate(refs, 1)]
                r = await c.post(f"{base}/images/edits", data=form, files=files, headers=_headers(srv))
            else:
                body = {"prompt": prompt, "model": model, "size": size, "n": 1, "response_format": "b64_json"}
                if seed is not None:
                    body["seed"] = seed % 2**31
                if negative:
                    body["negative_prompt"] = negative
                r = await c.post(f"{base}/images/generations", json=body, headers=_headers(srv))
    except httpx.HTTPError as exc:
        raise ServerMediaError(f"{srv.label} unreachable ({base}): {type(exc).__name__} {exc}") from exc
    if r.status_code != 200:
        raise ServerMediaError(f"{who} image failed: HTTP {r.status_code} {_error(r)}")
    data = (r.json().get("data") or [{}])[0]
    if not data.get("b64_json"):
        raise ServerMediaError(f"{who}: no image in the response")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(base64.b64decode(data["b64_json"]))
    return dest


# ---------- voices ----------

def server_voice(voice: str, gender: Optional[str], s: settings_store.Settings) -> str:
    """Map a character's Kokoro voice onto the server's voices: same position in the gender's list,
    so different characters keep different voices."""
    srv, _ = llm.server_role("tts", s)
    v = s.voices
    pool = (v.female if gender == "female" else v.male if gender == "male" else []) or srv.voices
    if gender is None and (v.narrator or srv.voices):
        return v.narrator or srv.voices[0]
    if not pool:
        raise llm.NotConfigured(f"server mode: {srv.label} lists no voices; test it or set voices in Settings")
    kokoro = config.VOICES.get(gender or "", [])
    i = kokoro.index(voice) if voice in kokoro else sum(map(ord, voice))  # stable across runs
    return pool[i % len(pool)]


async def speech(text: str, voice: str, dest: Path, *, instructions: str = "", speed: float = 1.0,
                 s: Optional[settings_store.Settings] = None) -> float:
    """Speak `text` with the server's TTS model into a WAV at `dest`. Returns its length in seconds."""
    import soundfile as sf
    srv, model = llm.server_role("tts", s)
    body = {"input": text, "model": model, "voice": voice, "response_format": "wav", "speed": speed,
            "language": "English"}
    if instructions:
        body["instructions"] = instructions
    try:
        async with httpx.AsyncClient(timeout=SPEECH_TIMEOUT_S) as c:
            r = await c.post(f"{srv.url_for(model)}/audio/speech", json=body, headers=_headers(srv))
    except httpx.HTTPError as exc:
        raise ServerMediaError(f"{srv.label} unreachable: {type(exc).__name__} {exc}") from exc
    if r.status_code != 200:
        raise ServerMediaError(f"{srv.label} ({model}) speech failed: HTTP {r.status_code} {_error(r)}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    info = sf.info(str(dest))
    return round(info.frames / info.samplerate, 2)


async def list_voices(srv: settings_store.InferenceServer) -> list[str]:
    """Speaker names from /audio/voices on every URL of the server, without repeats."""
    out: list[str] = []
    for url in srv.urls:
        out += [v for v in await _voices_at(srv, url.rstrip("/")) if v not in out]
    return out


async def _voices_at(srv: settings_store.InferenceServer, base: str) -> list[str]:
    """Speaker names from <base>/audio/voices ([] when that root has no TTS model)."""
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(f"{base}/audio/voices", headers=_headers(srv))
        if r.status_code != 200:
            return []
        d = r.json()
    except (httpx.HTTPError, ValueError):
        return []
    items = d.get("voices") if isinstance(d, dict) else d
    if isinstance(d, dict) and items is None:
        items = d.get("data") or []
    out = []
    for v in items or []:
        name = v if isinstance(v, str) else (v.get("name") or v.get("id") or v.get("voice")) if isinstance(v, dict) else None
        if name:
            out.append(str(name))
    return out
