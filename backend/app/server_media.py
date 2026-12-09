"""Server mode images and voices on vLLM-Omni (OpenAI-style endpoints); the same image requests run on
Qwen-Image-Edit in ComfyUI when this PC makes the images (Settings → This PC → image model).

- images: POST /images/generations (text only; edit models: /images/edits on a blank canvas) or /images/edits (multipart, reference images as
  repeated image[]: a reference-capable model such as Qwen-Image-Edit or FLUX.2 keeps faces/outfits).
  Prompts name the references "Picture 1..", in upload order.
- voices: POST /audio/speech -> WAV; GET /audio/voices lists the speakers.
- music: ACE-Step 1.5's API server (/release_task, /query_result, /v1/audio), the optional "music" role.
"""
from __future__ import annotations

import base64
import logging
import re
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
    if not settings_store.on_server(s.mode):
        return f"comfyui:{workflows.qwen_edit_unet()}"
    srv, model = llm.server_role("image", s)
    return f"{srv.label}:{model}"


def max_refs(s: Optional[settings_store.Settings] = None) -> int:
    """How many reference pictures one request takes (Qwen-Image-Edit in ComfyUI: 3)."""
    s = s or settings_store.load()
    return 8 if settings_store.on_server(s.mode) else workflows.QWEN_EDIT_MAX_REFS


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


CANVAS_HINT = "Picture 1 is an empty canvas: replace all of it with a new picture. "


def edit_only(model: str) -> bool:
    """Image-edit models (Qwen-Image-Edit, FLUX Kontext) need an input picture, even for a new image."""
    return bool(re.search(r"edit|kontext", model, re.I))


def blank_canvas(size: str) -> bytes:
    """A plain light-grey PNG of `size` (no Pillow in the backend)."""
    import struct
    import zlib
    w, h = (int(v) for v in size.split("x"))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\x00" + b"\xeb" * (w * 3)) * h
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


async def image(prompt: str, dest: Path, *, refs: Optional[list[Path]] = None, size: str = "768x1344",
                seed: Optional[int] = None, negative: str = "", s: Optional[settings_store.Settings] = None) -> Path:
    """Render one image with the server's image model (or Qwen-Image-Edit on this PC) and save it as PNG."""
    s = s or settings_store.load()
    refs = [p for p in refs or [] if p and Path(p).is_file()]
    if not settings_store.on_server(s.mode):
        return await _local_image(prompt, dest, [Path(p) for p in refs], size, seed, negative)
    srv, model = llm.server_role("image", s)
    base, who = srv.url_for(model), f"{srv.label} ({model})"

    async def edits(c: httpx.AsyncClient, pics: list[tuple[str, bytes, str]], text: str) -> httpx.Response:
        form = {"prompt": text, "model": model, "size": size, "n": "1", "response_format": "b64_json",
                "output_format": "png"}
        if seed is not None:
            form["seed"] = str(seed % 2**31)
        if negative:
            form["negative_prompt"] = negative
        return await c.post(f"{base}/images/edits", data=form, files=[("image[]", p) for p in pics],
                            headers=_headers(srv))

    async def on_canvas(c: httpx.AsyncClient) -> httpx.Response:
        # edit-only models (vLLM-Omni serves Qwen-Image-Edit on /images/edits only): paint on a blank picture
        return await edits(c, [("canvas.png", blank_canvas(size), "image/png")], CANVAS_HINT + prompt)

    try:
        async with httpx.AsyncClient(timeout=IMAGE_TIMEOUT_S) as c:
            if refs:
                r = await edits(c, [(f"ref{i}.jpg", jpeg_bytes(p), "image/jpeg") for i, p in enumerate(refs, 1)],
                                prompt)
            elif edit_only(model):
                r = await on_canvas(c)
            else:
                body = {"prompt": prompt, "model": model, "size": size, "n": 1, "response_format": "b64_json"}
                if seed is not None:
                    body["seed"] = seed % 2**31
                if negative:
                    body["negative_prompt"] = negative
                r = await c.post(f"{base}/images/generations", json=body, headers=_headers(srv))
                if r.status_code == 404:  # no text-to-image route on this server: try the edit route
                    log.info("%s: /images/generations not found, using /images/edits on a blank canvas", who)
                    r = await on_canvas(c)
    except httpx.HTTPError as exc:
        raise ServerMediaError(f"{srv.label} unreachable ({base}): {type(exc).__name__} {exc}") from exc
    if r.status_code != 200:
        raise ServerMediaError(f"{who} image failed: HTTP {r.status_code} {_error(r)} ({r.request.url})")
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


# Higgs TTS 3 takes delivery as inline tags (<|emotion:anger|>) instead of `instructions`
HIGGS_EMOTIONS = ("elation", "amusement", "enthusiasm", "determination", "pride", "contentment", "affection",
                  "relief", "contemplation", "confusion", "surprise", "awe", "longing", "arousal", "anger", "fear",
                  "disgust", "bitterness", "sadness", "shame", "helplessness")
_HIGGS_WORDS = [  # free-text emotion from the script -> Higgs emotion
    (("furious", "angry", "rage", "cold", "contempt", "hostile", "snap"), "anger"),
    (("bitter", "resent", "sarcas", "spite"), "bitterness"), (("disgust", "sneer"), "disgust"),
    (("scared", "afraid", "fear", "panic", "terrified", "nervous", "anxious"), "fear"),
    (("sad", "sorrow", "grief", "tearful", "hurt", "heartbroken", "crying"), "sadness"),
    (("ashamed", "shame", "guilt", "embarrass"), "shame"), (("helpless", "desperate", "pleading", "beg"), "helplessness"),
    (("shock", "surprise", "stunned", "gasp"), "surprise"), (("confus", "puzzled", "uncertain"), "confusion"),
    (("determin", "resolute", "firm", "defiant", "fierce"), "determination"), (("proud", "smug", "arrogant"), "pride"),
    (("tender", "loving", "affection", "gentle", "warm", "soft"), "affection"), (("relief", "relieved"), "relief"),
    (("amused", "teasing", "playful", "laugh"), "amusement"), (("excited", "eager", "enthusias"), "enthusiasm"),
    (("happy", "joy", "elated", "thrilled"), "elation"), (("longing", "wistful", "yearning"), "longing"),
    (("calm", "content", "satisfied"), "contentment"), (("thoughtful", "pensive", "reflect"), "contemplation"),
    (("awe", "amazed", "wonder"), "awe"), (("seductive", "flirt", "sultry"), "arousal"),
]


def higgs_tags(emotion: str) -> str:
    e = (emotion or "").lower()
    tags = ""
    for words, tag in _HIGGS_WORDS:
        if any(w in e for w in words):
            tags = f"<|emotion:{tag}|>"
            break
    if any(w in e for w in ("whisper", "hushed")):
        tags += "<|style:whispering|>"
    elif any(w in e for w in ("shout", "scream", "yell")):
        tags += "<|style:shouting|>"
    return tags


def clones(model: str) -> bool:
    """Models that speak in a reference voice (sample + transcript) instead of a named speaker."""
    return bool(re.search(r"higgs|base|clone|cosyvoice|index-?tts|fish|chatterbox", model, re.I))


async def speech(text: str, voice: str, dest: Path, *, instructions: str = "", speed: float = 1.0,
                 s: Optional[settings_store.Settings] = None, role: str = "tts", task_type: Optional[str] = None,
                 ref: Optional[Path] = None, ref_text: Optional[str] = None, emotion: str = "") -> float:
    """Speak `text` with the server's TTS model (or the voice-design role) into a WAV at `dest`; returns
    seconds. `ref` + `ref_text`: clone that voice (Qwen3-TTS Base, Higgs TTS 3, …); Higgs gets the emotion
    as inline tags."""
    import soundfile as sf
    srv, model = llm.server_role(role, s)
    higgs = "higgs" in model.lower()
    body = {"input": (higgs_tags(emotion) + text) if higgs else text, "model": model, "response_format": "wav",
            "speed": speed, "language": "English"}
    if voice and not ref:
        body["voice"] = voice
    if instructions and not higgs:
        body["instructions"] = instructions
    if task_type:
        body["task_type"] = task_type
    if ref:
        from .audio_engine import data_url
        body["ref_audio"], body["ref_text"] = data_url(ref), ref_text or ""
        if not higgs:
            body["task_type"] = "Base"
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


MUSIC_TIMEOUT_S = 900
MUSIC_POLL_S = 3.0


async def music(tags: str, seconds: float, seed: int, dest: Path, *,
                s: Optional[settings_store.Settings] = None) -> Path:
    """An instrumental score from ACE-Step 1.5's API server (the "music" role): POST /release_task, poll
    /query_result, download the file it names. The role's URL is the server root + /v1 like the others."""
    import asyncio
    import json
    import time
    srv, model = llm.server_role("music", s)
    root = re.sub(r"/v1/?$", "", srv.url_for(model))
    body = {"prompt": tags, "lyrics": "[Instrumental]", "audio_duration": round(seconds, 1), "model": model,
            "inference_steps": 8, "use_random_seed": False, "seed": seed, "batch_size": 1,
            "audio_format": "flac", "thinking": False}

    def unwrap(r: httpx.Response, what: str):
        if r.status_code != 200:
            raise ServerMediaError(f"{srv.label} ({model}) {what} failed: HTTP {r.status_code} {_error(r)}")
        d = r.json()
        if d.get("error"):
            raise ServerMediaError(f"{srv.label} ({model}) {what} failed: {d['error']}")
        return d.get("data")

    try:
        async with httpx.AsyncClient(timeout=60) as c:
            task = unwrap(await c.post(f"{root}/release_task", json=body, headers=_headers(srv)), "music")["task_id"]
            end = time.monotonic() + MUSIC_TIMEOUT_S
            while True:
                rows = unwrap(await c.post(f"{root}/query_result", json={"task_id_list": [task]},
                                           headers=_headers(srv)), "music status")
                row = next((x for x in rows or [] if x.get("task_id") == task), None) or {}
                if row.get("status") == 2:
                    raise ServerMediaError(f"{srv.label} ({model}) music failed: {str(row.get('result'))[:300]}")
                if row.get("status") == 1:
                    break
                if time.monotonic() > end:
                    raise ServerMediaError(f"{srv.label} ({model}) music took over {MUSIC_TIMEOUT_S} s")
                await asyncio.sleep(MUSIC_POLL_S)
            result = row.get("result")
            items = json.loads(result) if isinstance(result, str) else result
            file = (items or [{}])[0].get("file")
            if not file:
                raise ServerMediaError(f"{srv.label} ({model}) music: no file in the result")
            r = await c.get(file if file.startswith("http") else f"{root}{file}", headers=_headers(srv),
                            timeout=MUSIC_TIMEOUT_S)
            if r.status_code != 200:
                raise ServerMediaError(f"{srv.label} ({model}) music download failed: HTTP {r.status_code}")
    except httpx.HTTPError as exc:
        raise ServerMediaError(f"{srv.label} unreachable: {type(exc).__name__} {exc}") from exc
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return dest
