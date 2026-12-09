"""Stage 3c: sound beyond dialogue.

- music: an instrumental ACE-Step 1.5 score for the whole episode (music/score_<seed>.flac), in ComfyUI on
  this PC or, in the server modes, on the optional "music" role (ACE-Step's API server). It becomes the
  episode's music unless the user uploaded their own track.
- foley: HunyuanVideo-Foley per clip (sfx/<shot>_<seed>.flac), following what happens on screen; speech and
  music are steered out, assembly lays it under the dialogue. Clips that already have sound (LTX-2.3) are
  skipped: assembly uses their own audio the same way.
On this PC both can be switched off in Settings → This PC; in the server modes Foley is off and music runs
when a music model is picked.
"""
from __future__ import annotations

import logging
from typing import Optional

from .. import llm as llm_choice, metrics, server_media, settings_store, storage, workflows
from ..comfy_client import Comfy
from ..schemas import Project
from .common import Progress, new_seed, noop_progress, pick_shots, require_story

log = logging.getLogger(__name__)

AUTO_PREFIX = "music/score_"
GENRE_MUSIC = {
    "revenge": "dark cinematic thriller score, pulsing low strings, tense ostinato, heavy taiko hits",
    "romance": "romantic cinematic score, warm piano, soft strings, gentle swells",
    "ceo": "glossy modern drama score, sleek piano, pulsing synth bass, elegant strings",
    "werewolf": "dark fantasy score, ominous choir pads, tribal drums, deep brass",
    "family": "emotional family drama score, tender piano, cello, hopeful strings",
    "comedy": "light playful score, pizzicato strings, bouncy woodwinds",
    "horror": "dark horror ambience, eerie drones, dissonant strings, distant creaks, slow heartbeat pulse",
    "mystery": "mysterious suspense score, low piano motif, ticking pulse, airy pads",
    "urban legend": "unsettling lo-fi horror ambience, detuned music box, low drones",
}
FORMAT_MUSIC = {  # used unless the genre has its own entry
    "ad": "upbeat modern advertising music, bright and catchy, punchy drums, positive energy",
    "documentary": "ambient documentary underscore, evolving pads, soft piano, gentle pulse",
}


def music_tags(project: Project) -> str:
    story = require_story(project)
    moods = list(dict.fromkeys(sc.mood for sc in story.scenes if sc.mood))[:4]
    base = next((v for k, v in GENRE_MUSIC.items() if k in (project.genre or "").lower()),
                FORMAT_MUSIC.get(project.format, "cinematic short-drama underscore, piano, strings, subtle percussion"))
    return (f"{base}, {', '.join(moods)} mood, instrumental, no vocals, no singing, background score for dialogue, "
            "steady dynamics, film soundtrack").replace(" ,", ",")


def wants(kind: str, s: Optional[settings_store.Settings] = None) -> bool:
    s = s or settings_store.load()
    if settings_store.on_server(s.mode):
        return kind == "music" and bool(s.role("music"))
    return getattr(s.local, kind)


async def generate_music(project: Project, *, comfy: Optional[Comfy] = None, progress: Progress = noop_progress,
                         force: bool = False) -> Optional[str]:
    """An ACE-Step score as long as the episode (kept if the user uploaded music)."""
    s = settings_store.load()
    if not wants("music", s):
        return None
    if project.music and not project.music.startswith(AUTO_PREFIX):
        return None  # the user's own track wins
    pdir = storage.project_dir(project.id)
    if project.music and (pdir / project.music).is_file() and not force:
        return project.music
    story = require_story(project)
    seconds = min(240.0, max(10.0, sum(sh.duration_s for sc in story.scenes for sh in sc.shots) + 2))
    seed = new_seed()
    tags = music_tags(project)
    rel = f"{AUTO_PREFIX}{seed}.flac"
    if settings_store.on_server(s.mode):
        model = s.role("music")[1]
        await progress(f"Composing the score ({model} on the server)", 0.1)
        with metrics.timed("music", project.id, model=model, item="score", seed=seed, seconds_audio=seconds):
            await server_media.music(tags, seconds, seed, pdir / rel, s=s)
    else:
        await llm_choice.free_local()
        comfy = comfy or Comfy()
        await progress("Composing the score (ACE-Step)", 0.1)
        with metrics.timed("music", project.id, model="ace-step-1.5-turbo", item="score", seed=seed,
                           seconds_audio=seconds):
            files = await comfy.run(workflows.ace_music(tags, seconds, seed, f"dramagen/{project.id}/score"))
            await comfy.download(files[0], pdir / rel)
    project.music = rel
    storage.save(project)
    return rel


def foley_prompt(shot) -> str:
    return (f"Sound effects and ambience for this scene: {shot.visual}. Action: {shot.motion}. "
            "Realistic foley, room tone, no speech, no music.")


async def generate_foley(project: Project, shot_ids: Optional[list[str]] = None, *,
                         comfy: Optional[Comfy] = None, progress: Progress = noop_progress) -> int:
    """Foley for every shot with a clip (scene clips with model-spoken audio already carry their sound)."""
    if not wants("foley"):
        return 0
    pdir = storage.project_dir(project.id)
    from .assemble import has_audio
    shots = [sh for sh in pick_shots(project, shot_ids)  # clips with their own sound (LTX-2.3) keep it
             if sh.clip and (pdir / sh.clip).is_file() and not sh.clip_audio and not has_audio(pdir / sh.clip)]
    if not shots:
        return 0
    await llm_choice.free_local()
    comfy = comfy or Comfy()
    for n, sh in enumerate(shots):
        await progress(f"Sound effects {sh.id} ({n + 1}/{len(shots)})", n / len(shots))
        seed = new_seed()
        video = await comfy.upload(pdir / sh.clip, f"{project.id}_{sh.id}_clip.mp4")
        rel = f"sfx/{sh.id}_{seed}.flac"
        with metrics.timed("foley", project.id, model="hunyuanvideo-foley", item=sh.id, seed=seed):
            files = await comfy.run(workflows.foley(video, foley_prompt(sh), sh.duration_s, seed,
                                                    f"dramagen/{project.id}/sfx_{sh.id}"))
            await comfy.download(files[0], pdir / rel)
        sh.sfx = rel
        storage.save(project)
    return len(shots)
