"""Stage dispatch for jobs: each job reloads the project when it starts running."""
from __future__ import annotations

from typing import Optional

from .. import storage
from . import assemble, motion, script, series, sheets, sound, visuals, voice, voice_sheets
from .common import Progress, scaled

STAGES = ("script", "portraits", "keyframes", "voices", "voice_design", "clips", "sound", "assemble", "all")


async def write_script(project, progress: Progress):
    """Episodes get series context (cast, recap, plan); standalone dramas the plain premise flow."""
    if project.series_id:
        return await series.generate_episode_script(project, progress=progress)
    return await script.generate_script(project, progress=progress)


async def run_stage(project_id: str, stage: str, progress: Progress, *,
                    shot_ids: Optional[list[str]] = None, char_ids: Optional[list[str]] = None,
                    qc: bool = True) -> None:
    project = storage.load(project_id)
    if stage == "script":
        project.story = await write_script(project, progress)
        project.output = None
        storage.save(project)
    elif stage == "portraits":
        await visuals.generate_portraits(project, char_ids, progress=progress)
    elif stage == "keyframes":
        if project.series_id:  # same looks across episodes: series sheets + locations first
            await sheets.ensure_episode_refs(project, shot_ids, progress=scaled(progress, 0, 0.1))
            project = storage.load(project_id)
        await visuals.generate_keyframes(project, shot_ids, progress=progress, qc=qc)
    elif stage == "voices":
        await voice.generate_voices(project, shot_ids, progress=progress)
    elif stage == "voice_design":  # new voice for these characters (series level for episodes)
        ids = set(char_ids or [c.id for c in project.story.characters])
        if not await voice_sheets.ensure(project, ids, progress=progress, force=True):
            raise ValueError("no voice design model: switch on Qwen3-TTS (Settings → This PC) or, in server mode, "
                             "pick a voice design model")
    elif stage == "clips":
        await motion.generate_clips(project, shot_ids, progress=progress)
    elif stage == "sound":  # Foley for the clips (this PC) + the score (this PC or the server music role)
        await sound.generate_foley(project, shot_ids, progress=scaled(progress, 0, 0.8))
        if not shot_ids:
            await sound.generate_music(storage.load(project_id), progress=scaled(progress, 0.8, 1.0), force=True)
    elif stage == "assemble":
        await assemble.assemble(project, progress=progress)
    elif stage == "all":
        await run_all(project, progress)
    else:
        raise ValueError(f"unknown stage {stage!r}")


async def run_all(project, progress: Progress) -> None:
    """Fill in whatever is missing, then assemble. Existing assets are kept."""
    wan = project.video_mode != "kenburns"  # any AI video model
    if not project.story:
        project.story = await write_script(project, scaled(progress, 0, 0.05))
        storage.save(project)
    shots = [s for sc in project.story.scenes for s in sc.shots]
    missing_voice = [s.id for s in shots if any(not ln.audio for ln in s.dialogue)]
    if missing_voice:
        await voice.generate_voices(project, missing_voice, progress=scaled(progress, 0.05, 0.08))
    missing_kf = [s.id for s in shots if not s.keyframe]
    if missing_kf and project.series_id:
        await sheets.ensure_episode_refs(project, missing_kf, progress=scaled(progress, 0.08, 0.1))
    if missing_kf:
        await visuals.generate_keyframes(project, missing_kf,
                                         progress=scaled(progress, 0.08, 0.3 if wan else 0.85))
    if wan:
        # a clip from a different video model counts as missing
        missing_clip = [s.id for s in shots if not s.clip or (s.clip_model or "wan5b") != project.video_mode]
        if missing_clip:
            await motion.generate_clips(project, missing_clip, progress=scaled(progress, 0.3, 0.88))
        project = storage.load(project.id)
        missing_sfx = [s.id for sc in project.story.scenes for s in sc.shots if not s.sfx]
        if missing_sfx:
            await sound.generate_foley(project, missing_sfx, progress=scaled(progress, 0.88, 0.91))
    project = storage.load(project.id)
    await sound.generate_music(project, progress=scaled(progress, 0.91 if wan else 0.85, 0.92 if wan else 0.86))
    await assemble.assemble(storage.load(project.id), progress=scaled(progress, 0.92 if wan else 0.86, 1.0))
