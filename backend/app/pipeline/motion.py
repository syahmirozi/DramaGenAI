"""Stage 3a: keyframe -> short video clip with the project's video model.

Models are registered in VIDEO_MODELS (workflows in workflows.py). Clips are capped per model
(render time grows fast with length on a 12 GB card); assembly slows/holds them to fill the
shot. In 'kenburns' mode this stage is skipped and assembly animates the keyframe instead.
"""
from __future__ import annotations

import logging
import time
from functools import partial
from dataclasses import dataclass
from typing import Callable, Optional

from .. import config, metrics, storage, workflows
from ..comfy_client import Comfy
from ..ollama_client import Ollama
from ..schemas import Project, Shot
from .common import Progress, char_map, new_seed, noop_progress, pick_shots
from .visuals import _replace_names

log = logging.getLogger(__name__)

NEGATIVE = ("static, still image, frozen, slow motion, blurry, distorted face, deformed hands, extra limbs, "
            "morphing, flicker, subtitles, text, watermark, scene cut, transition")


@dataclass(frozen=True)
class VideoModel:
    key: str
    label: str
    fps: int
    max_s: float
    frame_step: int          # frames must be frame_step*k + 1
    build: Callable[..., dict]


def _frames(duration_s: float, m: "VideoModel") -> int:
    secs = min(duration_s, m.max_s)
    k = max(2, round(secs * m.fps / m.frame_step))
    return m.frame_step * k + 1


VIDEO_MODELS: dict[str, VideoModel] = {
    "wan5b": VideoModel("wan5b", "Wan 2.2 5B (fast)", config.CLIP_FPS, config.CLIP_MAX_S, 4, workflows.wan_i2v),
    "wan14b": VideoModel("wan14b", "Wan 2.2 14B (best motion)", 16, 5.0, 4, workflows.wan14b_i2v),
    "ltx23": VideoModel("ltx23", "LTX-2.3 HQ (Q4 + 2x upscale)", 24, 5.0, 8,
                        partial(workflows.ltx23_i2v, width=config.LTX_W, height=config.LTX_H,
                                upscale=config.LTX_UPSCALE)),
}


def clip_frames(duration_s: float, model: str = "wan5b") -> int:
    return _frames(duration_s, VIDEO_MODELS[model])


def motion_prompt(shot: Shot, chars) -> str:
    names = list(chars.values())
    return (f"{_replace_names(shot.motion, names)}. {_replace_names(shot.visual, names)}. "
            "Clear, natural body movement and expressive acting, consistent faces, cinematic camera.")


async def render_clip(project: Project, shot: Shot, model_key: str, comfy: Comfy, dest_rel: str,
                      on_tick=None, seed: Optional[int] = None) -> dict:
    """Render one clip with a given model into the project folder. Returns timing info."""
    m = VIDEO_MODELS[model_key]
    pdir = storage.project_dir(project.id)
    frames = clip_frames(shot.duration_s, model_key)
    image = await comfy.upload(pdir / shot.keyframe, f"{project.id}_{shot.id}_kf.png")
    seed = seed or new_seed()
    wf = m.build(image, motion_prompt(shot, char_map(project)), NEGATIVE, seed, frames,
                 f"dramagen/{project.id}/{model_key}_{shot.id}")
    t0 = time.time()
    files = await comfy.run(wf, on_tick=on_tick)
    video = next((f for f in files if f["filename"].endswith((".mp4", ".webm"))), files[0])
    await comfy.download(video, pdir / dest_rel)
    return {"seed": seed, "frames": frames, "fps": m.fps, "seconds": round(time.time() - t0, 1)}


async def generate_clips(project: Project, shot_ids: Optional[list[str]] = None, *,
                         comfy: Optional[Comfy] = None, progress: Progress = noop_progress) -> None:
    if project.video_mode not in VIDEO_MODELS:
        raise ValueError(f"video mode {project.video_mode!r} doesn't render clips")
    comfy = comfy or Comfy()
    shots = [s for s in pick_shots(project, shot_ids) if s.keyframe]
    if not shots:
        raise ValueError("no keyframes yet; generate keyframes first")
    await Ollama().unload()
    await Ollama(model=config.VISION_MODEL).unload()
    key = project.video_mode
    for i, shot in enumerate(shots):
        frames = clip_frames(shot.duration_s, key)
        base = i / len(shots)
        label = f"Clip {shot.id} ({i + 1}/{len(shots)}, {VIDEO_MODELS[key].label}, {frames} frames)"

        async def tick(elapsed, base=base, label=label):
            await progress(f"{label} {elapsed:.0f}s", base)

        await progress(label, base)
        seed = new_seed()
        rel = f"clips/{shot.id}_{key}_{seed}.mp4"
        with metrics.timed("clips", project.id, model=key, item=shot.id, frames=frames,
                           fps=VIDEO_MODELS[key].fps, seed=seed) as m:
            info = await render_clip(project, shot, key, comfy, rel, on_tick=tick, seed=seed)
            m["render_s"] = info["seconds"]
        shot.clip, shot.clip_seed, shot.clip_model = rel, seed, key
        storage.save(project)
