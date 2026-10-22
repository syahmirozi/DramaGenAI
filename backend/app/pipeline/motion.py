"""Stage 3a: keyframe -> short video clip with the project's video model.

Local models are registered in VIDEO_MODELS (workflows in workflows.py). Clips are capped per model
(render time grows fast with length on a 12 GB card); assembly slows/holds them to fill the
shot. Cloud models (fal.ai / Replicate, see cloud_video.py) render each shot at its own length.
In 'kenburns' mode this stage is skipped and assembly animates the keyframe instead.
"""
from __future__ import annotations

import logging
import time
from functools import partial
from dataclasses import dataclass
from typing import Callable, Optional

from pydantic import BaseModel

from .. import cloud_video, config, metrics, settings_store, storage, workflows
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


LOCAL_HINTS = {"wan5b": "AI motion, ~4 min/shot", "wan14b": "best motion, ~8 min/shot",
               "ltx23": "AI motion + sound, ~7 min/shot"}


class VideoModeInfo(BaseModel):
    key: str
    label: str
    kind: str                      # "pan" | "local" | "cloud"
    hint: str = ""
    provider: Optional[str] = None
    usd_per_s: Optional[float] = None
    available: bool = True         # cloud: provider key is set
    audio: bool = False
    scene: bool = False            # cloud scene mode: one clip per scene, dialogue spoken by the model


def video_modes(s: Optional[settings_store.Settings] = None) -> dict[str, VideoModeInfo]:
    """Every selectable video mode: pan/zoom, local ComfyUI models, cloud models."""
    s = s or settings_store.load()
    out = {"kenburns": VideoModeInfo(key="kenburns", label="Pan/zoom", kind="pan", hint="fastest, no AI motion")}
    for m in VIDEO_MODELS.values():
        out[m.key] = VideoModeInfo(key=m.key, label=m.label, kind="local", hint=LOCAL_HINTS.get(m.key, ""),
                                   audio=m.key == "ltx23")
    for m in cloud_video.models(s).values():
        out[m.key] = VideoModeInfo(key=m.key, label=m.label, kind="cloud", provider=m.provider,
                                   hint=m.hint, usd_per_s=m.usd_per_s, available=bool(s.cloud_key(m.provider)),
                                   audio=m.audio, scene=bool(m.scene_adapter))
    return out


def clip_frames(duration_s: float, model: str = "wan5b") -> int:
    return _frames(duration_s, VIDEO_MODELS[model])


def motion_prompt(shot: Shot, chars) -> str:
    names = list(chars.values())
    return (f"{_replace_names(shot.motion, names)}. {_replace_names(shot.visual, names)}. "
            "Clear, natural body movement and expressive acting, consistent faces, cinematic camera.")


async def render_clip(project: Project, shot: Shot, model_key: str, comfy: Comfy, dest_rel: str,
                      on_tick=None, seed: Optional[int] = None) -> dict:
    """Render one clip with a given model into the project folder. Returns timing info."""
    pdir = storage.project_dir(project.id)
    cloud = cloud_video.models().get(model_key)
    if cloud and cloud.scene_adapter:
        raise ValueError(f"{cloud.label} renders whole scenes; compare it on an episode instead of per shot")
    if cloud and model_key not in VIDEO_MODELS:
        seed = seed or new_seed()
        return await cloud_video.render(cloud, pdir / shot.keyframe, motion_prompt(shot, char_map(project)), NEGATIVE,
                                        shot.duration_s, pdir / dest_rel, seed=seed, on_tick=on_tick)
    m = VIDEO_MODELS[model_key]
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
    key = project.video_mode
    cloud = None if key in VIDEO_MODELS else cloud_video.models().get(key)
    if key not in VIDEO_MODELS and not cloud:
        raise ValueError(f"video mode {key!r} doesn't render clips")
    if cloud and cloud.scene_adapter:  # one clip per scene with references + spoken dialogue
        from . import scene_clips
        return await scene_clips.generate(project, cloud, shot_ids, progress=progress)
    comfy = comfy or Comfy()
    shots = [s for s in pick_shots(project, shot_ids) if s.keyframe]
    if not shots:
        raise ValueError("no keyframes yet; generate keyframes first")
    if cloud:  # paid API: check the key and the budget before the first request
        s = settings_store.load()
        cloud_video.require_key(cloud, s)
        est = sum(cloud_video.estimate_usd(cloud, sh.duration_s) for sh in shots)
        if est > s.cloud_budget_usd:
            raise ValueError(f"{cloud.label}: {len(shots)} clips would cost about ${est:.2f}, over the "
                             f"${s.cloud_budget_usd:.2f} per-job budget (Settings). Raise it or pick fewer shots.")
    else:
        await Ollama().unload()
        await Ollama(model=config.VISION_MODEL).unload()
    for i, shot in enumerate(shots):
        base = i / len(shots)
        if cloud:
            frames, fps = None, None
            label = (f"Clip {shot.id} ({i + 1}/{len(shots)}, {cloud.label}, "
                     f"{cloud_video.pick_duration(cloud, shot.duration_s)}s, ~${cloud_video.estimate_usd(cloud, shot.duration_s):.2f})")
        else:
            frames, fps = clip_frames(shot.duration_s, key), VIDEO_MODELS[key].fps
            label = f"Clip {shot.id} ({i + 1}/{len(shots)}, {VIDEO_MODELS[key].label}, {frames} frames)"

        async def tick(elapsed, base=base, label=label):
            await progress(f"{label} {elapsed:.0f}s", base)

        await progress(label, base)
        seed = new_seed()
        rel = f"clips/{shot.id}_{key}_{seed}.mp4"
        with metrics.timed("clips", project.id, model=key, item=shot.id, frames=frames, fps=fps, seed=seed) as m:
            info = await render_clip(project, shot, key, comfy, rel, on_tick=tick, seed=seed)
            m["render_s"] = info["seconds"]
            if cloud:
                m.update(provider=cloud.provider, usd=info["usd"], clip_s=info["duration"])
        shot.clip, shot.clip_seed, shot.clip_model = rel, seed, key
        shot.clip_offset_s, shot.clip_audio = None, False
        storage.save(project)
