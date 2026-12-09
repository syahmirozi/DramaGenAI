"""Stage 3b: dialogue audio. A designed voice per character (voice_sheets.py) cloned for every line, or named
voices: Kokoro on this PC (in-process, or in the audio engine), the server's speakers in server mode."""
from __future__ import annotations

import asyncio
import functools
import logging
from typing import Optional

from .. import config, metrics, storage
from ..schemas import Project
from .common import Progress, char_map, noop_progress, pick_shots

log = logging.getLogger(__name__)
SAMPLE_RATE = 24000


@functools.lru_cache(maxsize=2)
def _pipeline(lang_code: str):
    try:
        from kokoro import KPipeline  # heavy import, only when needed
    except ImportError as exc:  # the shared desktop installer leaves Kokoro/torch out (~2 GB)
        raise RuntimeError("Kokoro voices aren't installed in this build (local and Claude mode need them): "
                           "use server mode for voices, or run from source with backend\\.venv") from exc
    return KPipeline(lang_code=lang_code, repo_id="hexgrad/Kokoro-82M")


@functools.lru_cache(maxsize=1)
def _kokoro_installed() -> bool:
    import importlib.util
    return importlib.util.find_spec("kokoro") is not None


def _speed_for(emotion: str) -> float:
    e = emotion.lower()
    if any(w in e for w in ("angry", "furious", "panic", "urgent", "excited", "shout")):
        return 1.1
    if any(w in e for w in ("sad", "hurt", "sorrow", "tired", "whisper", "tender")):
        return 0.92
    return 1.0


def synth(text: str, voice: str, speed: float, path) -> float:
    import numpy as np
    import soundfile as sf
    lang = "b" if voice.startswith("b") else "a"
    chunks = [a for _, _, a in _pipeline(lang)(text, voice=voice, speed=speed)]
    audio = np.concatenate(chunks) if chunks else np.zeros(SAMPLE_RATE // 2, dtype="float32")
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, audio, SAMPLE_RATE)
    return round(len(audio) / SAMPLE_RATE, 2)


async def generate_voices(project: Project, shot_ids: Optional[list[str]] = None, *,
                          progress: Progress = noop_progress) -> None:
    """Every dialogue line as a WAV. Characters with a voice sheet (designed sample) are cloned: Qwen3-TTS in
    the audio engine on this PC, or the server's clone-capable TTS (Qwen3-TTS Base, Higgs TTS 3 with emotion
    tags). Otherwise named voices: Kokoro on this PC, the server's speakers in server mode."""
    from .. import audio_engine, server_media, settings_store  # late: server_media -> cloud_video -> assemble -> voice
    from . import voice_sheets
    s = settings_store.load()
    server = settings_store.on_server(s.mode)
    chars = char_map(project)
    pdir = storage.project_dir(project.id)
    shots = pick_shots(project, shot_ids)
    lines = [(s, i, ln) for s in shots for i, ln in enumerate(s.dialogue)]
    speakers = {ln.character_id for _, _, ln in lines if ln.character_id in chars}
    tts_model = s.role("tts")[1] if server and s.role("tts") else ""
    if not server:
        await audio_engine.ensure_running()
    want_clone = server_media.clones(tts_model) if server else s.local.voice_engine == "qwen3"
    local_clone = (not server and want_clone and audio_engine.CLONE in await audio_engine.models())
    if local_clone:  # Qwen3-TTS shares the GPU: ComfyUI (and Ollama) let go first
        from ..ollama_client import Ollama, free_comfy
        await free_comfy()
        if s.mode == "local":
            await Ollama().unload()
    if (server and want_clone) or local_clone:
        if await voice_sheets.ensure(project, speakers, progress=lambda m, p: progress(m, 0.2 * p)):
            chars = char_map(project)  # samples were copied into the episode's characters
    kokoro_here = _kokoro_installed()
    for n, (shot, i, ln) in enumerate(lines):
        await progress(f"Voice {shot.id} line {i + 1}", 0.2 + 0.8 * n / max(1, len(lines)))
        c = chars.get(ln.character_id)
        voice = c.voice if c else config.NARRATOR_VOICE
        sample = pdir / c.voice_sample if c and c.voice_sample and (pdir / c.voice_sample).is_file() else None
        rel = f"audio/{shot.id}_{i}.wav"
        speed = _speed_for(ln.emotion)
        item = f"{shot.id}_{i}"
        if server:
            ref = sample if want_clone else None
            sv = "" if ref else server_media.server_voice(voice, c.gender if c else None, s)
            with metrics.timed("voices", project.id, model=f"server:{tts_model if ref else sv}", item=item) as m:
                ln.audio_s = await server_media.speech(ln.text, sv, pdir / rel, speed=speed, s=s, ref=ref,
                                                       ref_text=c.voice_text if ref else None, emotion=ln.emotion,
                                                       instructions=f"Speak {ln.emotion}." if ln.emotion else "")
                m["audio_s"] = ln.audio_s
        elif local_clone and sample:
            with metrics.timed("voices", project.id, model="local:qwen3-tts-base", item=item) as m:
                ln.audio_s = await audio_engine.speech(pdir / rel, ln.text, audio_engine.CLONE, speed=speed,
                                                       ref=sample, ref_text=c.voice_text)
                m["audio_s"] = ln.audio_s
        elif kokoro_here:
            with metrics.timed("voices", project.id, model=f"kokoro:{voice}", item=item) as m:
                ln.audio_s = await asyncio.to_thread(synth, ln.text, voice, speed, pdir / rel)
                m["audio_s"] = ln.audio_s
        else:  # installed app: Kokoro lives in the audio engine
            with metrics.timed("voices", project.id, model=f"engine-kokoro:{voice}", item=item) as m:
                ln.audio_s = await audio_engine.speech(pdir / rel, ln.text, "kokoro", voice=voice, speed=speed)
                m["audio_s"] = ln.audio_s
        ln.audio = rel
    # make sure every shot is long enough for its lines (+ gaps)
    for shot in shots:
        need = speech_length(shot)
        if need > shot.duration_s:
            shot.duration_s = round(need, 1)
    storage.save(project)


LEAD_IN_S = 0.25
LINE_GAP_S = 0.3
TAIL_S = 0.35


def speech_length(shot) -> float:
    spoken = [ln.audio_s for ln in shot.dialogue if ln.audio_s]
    if not spoken:
        return 0.0
    return LEAD_IN_S + sum(spoken) + LINE_GAP_S * (len(spoken) - 1) + TAIL_S
