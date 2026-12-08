"""Client for the local audio engine (engines/audio_server.py, port 8190): Kokoro + Qwen3-TTS on this PC.

Same request shape as a vLLM-Omni server's /v1/audio/speech, so voice.py treats both alike."""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

import httpx

from .runtime import AUDIO_URL

DESIGN = "qwen3-tts-voicedesign"
CLONE = "qwen3-tts-base"
TIMEOUT_S = 600   # the first request loads a 1.7B model


class AudioEngineError(RuntimeError):
    pass


def data_url(path: Path) -> str:
    return "data:audio/wav;base64," + base64.b64encode(Path(path).read_bytes()).decode()


async def models() -> list[str]:
    """Models the engine has installed ([] when it isn't running)."""
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{AUDIO_URL}/v1/models")
        return [m["id"] for m in r.json().get("data", [])] if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError):
        return []


async def speech(dest: Path, text: str, model: str, *, voice: Optional[str] = None, speed: float = 1.0,
                 instructions: Optional[str] = None, ref: Optional[Path] = None, ref_text: Optional[str] = None,
                 seed: Optional[int] = None) -> float:
    """Render `text` into a WAV at `dest`; returns its length in seconds."""
    import soundfile as sf
    body: dict = {"model": model, "input": text, "speed": speed, "language": "English"}
    if voice:
        body["voice"] = voice
    if instructions:
        body["instructions"], body["task_type"] = instructions, "VoiceDesign"
    if ref:
        body["ref_audio"], body["ref_text"], body["task_type"] = data_url(ref), ref_text or "", "Base"
    if seed is not None:
        body["seed"] = seed
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as c:
            r = await c.post(f"{AUDIO_URL}/v1/audio/speech", json=body)
    except httpx.HTTPError as exc:
        raise AudioEngineError(f"audio engine unreachable ({AUDIO_URL}): {type(exc).__name__}") from exc
    if r.status_code != 200:
        raise AudioEngineError(f"audio engine {r.status_code}: {r.text[:300]}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    info = sf.info(str(dest))
    return round(info.frames / info.samplerate, 2)


async def free() -> None:
    """Unload Qwen3-TTS from the GPU before ComfyUI work (no-op when the engine isn't running)."""
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            await c.post(f"{AUDIO_URL}/free")
    except httpx.HTTPError:
        pass
