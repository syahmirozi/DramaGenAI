"""Stage 3b: dialogue audio with Kokoro (CPU, in-process) in local mode, or the server's TTS model in server mode."""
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
    """Kokoro on this PC (local mode) or the server's TTS model (server mode, emotion as an instruction)."""
    from .. import server_media, settings_store  # late: server_media imports cloud_video -> assemble -> voice
    s = settings_store.load()
    server = s.mode == "server"
    chars = char_map(project)
    pdir = storage.project_dir(project.id)
    shots = pick_shots(project, shot_ids)
    lines = [(s, i, ln) for s in shots for i, ln in enumerate(s.dialogue)]
    for n, (shot, i, ln) in enumerate(lines):
        await progress(f"Voice {shot.id} line {i + 1}", n / max(1, len(lines)))
        c = chars.get(ln.character_id)
        voice = c.voice if c else config.NARRATOR_VOICE
        rel = f"audio/{shot.id}_{i}.wav"
        if server:
            sv = server_media.server_voice(voice, c.gender if c else None, s)
            with metrics.timed("voices", project.id, model=f"server:{sv}", item=f"{shot.id}_{i}") as m:
                ln.audio_s = await server_media.speech(ln.text, sv, pdir / rel, speed=_speed_for(ln.emotion),
                                                       instructions=f"Speak {ln.emotion}." if ln.emotion else "", s=s)
                m["audio_s"] = ln.audio_s
        else:
            with metrics.timed("voices", project.id, model=f"kokoro:{voice}", item=f"{shot.id}_{i}") as m:
                ln.audio_s = await asyncio.to_thread(synth, ln.text, voice, _speed_for(ln.emotion), pdir / rel)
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
