"""Voice sheets: one designed voice per character, saved as a short sample that every line is cloned from.

Design = Qwen3-TTS VoiceDesign from the character's `voice_style` (written by the script LLM) or, when that's
empty, from age, gender, role and personality. On this PC it runs in the audio engine; in server mode on
the optional "voice design" role. Series characters get theirs at series level and episodes copy them
(like the reference sheets), so a character sounds the same in every episode.
"""
from __future__ import annotations

import logging
from typing import Optional, Union

from .. import audio_engine, metrics, settings_store, storage
from ..schemas import Character, Project, Series
from .common import Progress, new_seed, noop_progress

log = logging.getLogger(__name__)

# ~7 s, mixed sentence types so the clone picks up pace and intonation
SAMPLE_TEXT = ("I never thought I'd see you here again. After everything you did, you still owe me the truth. "
               "So tell me, right now: what really happened that night?")

Owner = Union[Series, Project]


def describe(c: Character) -> str:
    """Voice description for VoiceDesign (English, concrete)."""
    who = f"{c.age}-year-old {'woman' if c.gender == 'female' else 'man'}"
    if c.voice_style:
        return f"A {who}'s voice: {c.voice_style}. Natural, cinematic drama acting, clear studio recording."
    return (f"The voice of a {who}, {c.role} in a short drama; personality: {c.personality}. "
            "A distinctive, natural voice with fitting pitch and pace, clear studio recording.")


async def design_engine(s: Optional[settings_store.Settings] = None) -> Optional[str]:
    """'local' (audio engine), 'server' (voice design role) or None (no designed voices: named voices)."""
    s = s or settings_store.load()
    if settings_store.on_server(s.mode):
        return "server" if s.role("voice") else None
    if s.local.voice_engine != "qwen3":
        return None
    await audio_engine.ensure_running()
    return "local" if audio_engine.DESIGN in await audio_engine.models() else None


async def design(owner: Owner, c: Character, engine: str, seed: Optional[int] = None) -> None:
    """Render a new sample for `c` (seed-suffixed file: re-designing never overwrites)."""
    from .. import server_media
    base = storage.series_dir(owner.id) if isinstance(owner, Series) else storage.project_dir(owner.id)
    seed = seed or new_seed()
    rel = f"characters/{c.id}_voice_{seed}.wav"
    desc = describe(c)
    with metrics.timed("voice_design", owner.id, model="local:qwen3-tts-voicedesign" if engine == "local"
                       else "server:voice", item=c.id, seed=seed):
        if engine == "local":
            from ..ollama_client import free_comfy
            await free_comfy()  # Qwen3-TTS needs the VRAM SDXL / video models may still hold
            await audio_engine.speech(base / rel, SAMPLE_TEXT, audio_engine.DESIGN, instructions=desc, seed=seed)
        else:
            await server_media.speech(SAMPLE_TEXT, "", base / rel, role="voice", task_type="VoiceDesign",
                                      instructions=desc)
    c.voice_sample, c.voice_text, c.voice_seed = rel, SAMPLE_TEXT, seed


async def ensure(project: Project, char_ids: set[str], *, progress: Progress = noop_progress,
                 force: bool = False) -> bool:
    """Every speaking character in `char_ids` has a voice sample (designed at series level for episodes and
    copied in). Returns False when no design engine is available (named voices are used instead)."""
    engine = await design_engine()
    if not engine or not project.story:
        return False
    series = storage.load_series(project.series_id) if project.series_id else None
    owner: Owner = series or project
    cast = series.characters if series else project.story.characters
    pdir_owner = storage.series_dir(owner.id) if series else storage.project_dir(owner.id)
    todo = [c for c in cast if c.id in char_ids
            and (force or not c.voice_sample or not (pdir_owner / c.voice_sample).is_file())]
    for i, c in enumerate(todo):
        await progress(f"Designing {c.name}'s voice", i / max(1, len(todo)))
        await design(owner, c, engine)
    if series:
        if todo:
            storage.save_series(series)
        from .sheets import copy_files
        by_id = {c.id: c for c in series.characters}
        for c in project.story.characters:
            sc = by_id.get(c.id)
            if sc and sc.voice_sample:
                c.voice_sample, c.voice_text, c.voice_seed = sc.voice_sample, sc.voice_text, sc.voice_seed
                copy_files(series, project, [sc.voice_sample])
    storage.save(project)
    return True


async def design_cast(series: Series, char_ids: Optional[list[str]] = None, *, progress: Progress = noop_progress,
                      force: bool = True) -> int:
    """Series → Voices: (re)design voices for these characters (default: everyone without one)."""
    engine = await design_engine()
    if not engine:
        raise ValueError("no voice design model: switch on Qwen3-TTS (Settings → This PC → voices) or, in server "
                         "mode, pick a voice design model")
    base = storage.series_dir(series.id)
    todo = [c for c in series.characters if (char_ids and c.id in char_ids)
            or (not char_ids and (not c.voice_sample or not (base / c.voice_sample).is_file()))]
    for i, c in enumerate(todo):
        await progress(f"Designing {c.name}'s voice", i / max(1, len(todo)))
        await design(series, c, engine)
        storage.save_series(series)
    return len(todo)
