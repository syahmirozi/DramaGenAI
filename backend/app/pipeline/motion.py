"""Stage 3a: keyframe -> short video clip with the project's video model.

Local models are registered in VIDEO_MODELS (workflows in workflows.py). Clips are capped per model
(render time grows fast with length on a 12 GB card); assembly slows/holds them to fill the
shot. Remote models (fal.ai / Replicate / the user's inference servers, see cloud_video.py) render each
shot at its own length; a model on several servers renders several shots at once.
In 'kenburns' mode this stage is skipped and assembly animates the keyframe instead.
"""
from __future__ import annotations

import logging
import time
from functools import partial
from dataclasses import dataclass
from typing import Callable, Optional

from pydantic import BaseModel

from .. import cloud_video, config, llm as llm_choice, metrics, settings_store, storage, workflows
from ..comfy_client import Comfy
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
    refs: bool = False       # also takes the people's sheet fronts (build(..., refs=[uploaded names]))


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
    "vace": VideoModel("vace", "Wan 2.1 VACE 14B (sheets as refs)", 16, 5.0, 4, workflows.wan_vace, refs=True),
}


LOCAL_HINTS = {"wan5b": "AI motion, ~4 min/shot", "wan14b": "best motion, ~8 min/shot",
               "ltx23": "AI motion + sound, ~7 min/shot",
               "vace": "keyframe + character sheets, keeps faces/outfits"}


class VideoModeInfo(BaseModel):
    key: str
    label: str
    kind: str                      # "pan" | "local" | "server" | "cloud"
    hint: str = ""
    provider: Optional[str] = None
    usd_per_s: Optional[float] = None
    available: bool = True         # cloud: provider key is set; server: the server is still configured
    servers: list[str] = []        # server: labels of the servers it runs on
    audio: bool = False
    scene: bool = False            # cloud scene mode: one clip per scene, dialogue spoken by the model


def video_modes(s: Optional[settings_store.Settings] = None) -> dict[str, VideoModeInfo]:
    """Every selectable video mode: pan/zoom, local ComfyUI models, inference-server models, cloud models.
    Local models are available in local and Claude mode, server models only in server mode."""
    s = s or settings_store.load()
    local = settings_store.on_pc(s.mode)
    out = {"kenburns": VideoModeInfo(key="kenburns", label="Pan/zoom", kind="pan", hint="fastest, no AI motion")}
    for m in VIDEO_MODELS.values():
        out[m.key] = VideoModeInfo(key=m.key, label=m.label, kind="local", available=local,
                                   hint=LOCAL_HINTS.get(m.key, "") if local else "runs on this PC (local or Claude mode)",
                                   audio=m.key == "ltx23")
    for m in cloud_video.models(s).values():
        if m.provider == "server":
            pool = cloud_video.server_pool(m, s)
            out[m.key] = VideoModeInfo(key=m.key, label=m.label, kind="server", provider="server",
                                       hint=m.hint if not local else "runs on your servers (server mode)",
                                       available=bool(pool) and not local, servers=[x.label for x in pool],
                                       audio=m.audio, scene=bool(m.scene_adapter))
            continue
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


def sheet_refs(project: Project, shot: Shot, limit: int = 3) -> list:
    """Sheet front views (or faces / portraits) of the shot's people, in the scene's looks, left -> right."""
    from . import sheets
    pdir = storage.project_dir(project.id)
    chars = char_map(project)
    scene = next((sc for sc in (project.story.scenes if project.story else []) if any(s.id == shot.id for s in sc.shots)), None)
    out = []
    for cid in [c for c in shot.characters if c in chars][:limit]:
        look = sheets.look_of(chars[cid], scene.looks.get(cid) if scene else None)
        rel = look.sheet.get("front") or look.sheet.get("face") or (chars[cid].portrait if look.id == sheets.DEFAULT else None)
        if rel and (pdir / rel).is_file():
            out.append(pdir / rel)
    return out


async def render_clip(project: Project, shot: Shot, model_key: str, comfy: Comfy, dest_rel: str,
                      on_tick=None, seed: Optional[int] = None, server=None) -> dict:
    """Render one clip with a given model into the project folder. Returns timing info.
    `server`: which inference server renders it (server models; default the first)."""
    pdir = storage.project_dir(project.id)
    cloud = cloud_video.models().get(model_key)
    if cloud and cloud.scene_adapter:
        raise ValueError(f"{cloud.label} renders whole scenes; compare it on an episode instead of per shot")
    if cloud and model_key not in VIDEO_MODELS:
        seed = seed or new_seed()
        prompt = motion_prompt(shot, char_map(project))
        if cloud.prompt_prefix:  # reference models don't take the look from a first frame: name the style
            from .scene_clips import STYLE_LINE
            prompt = f"{STYLE_LINE.get(project.style, STYLE_LINE['realistic'])} {prompt}"
        return await cloud_video.render(cloud, pdir / shot.keyframe, prompt, NEGATIVE,
                                        shot.duration_s, pdir / dest_rel, seed=seed, on_tick=on_tick,
                                        server=server)
    m = VIDEO_MODELS[model_key]
    frames = clip_frames(shot.duration_s, model_key)
    image = await comfy.upload(pdir / shot.keyframe, f"{project.id}_{shot.id}_kf.png")
    seed = seed or new_seed()
    extra = {}
    if m.refs:
        extra["refs"] = [await comfy.upload(p, f"{project.id}_{p.name}") for p in sheet_refs(project, shot)]
    wf = m.build(image, motion_prompt(shot, char_map(project)), NEGATIVE, seed, frames,
                 f"dramagen/{project.id}/{model_key}_{shot.id}", **extra)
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
    mode = settings_store.load().mode
    if settings_store.on_server(mode) and key in VIDEO_MODELS:
        raise ValueError(f"{VIDEO_MODELS[key].label} runs on this PC, but the app is in server mode: "
                         "pick a server video model for this episode")
    if settings_store.on_pc(mode) and cloud and cloud.provider == "server":
        raise ValueError(f"{cloud.label} runs on your servers, but the app runs on this PC: "
                         "pick a local video model or restart in server mode")
    if cloud and cloud.scene_adapter:  # one clip per scene with references + spoken dialogue
        from . import scene_clips
        return await scene_clips.generate(project, cloud, shot_ids, progress=progress)
    comfy = comfy or Comfy()
    shots = [s for s in pick_shots(project, shot_ids) if s.keyframe]
    if not shots:
        raise ValueError("no keyframes yet; generate keyframes first")
    s = settings_store.load()
    if cloud:  # check the key (or server) and, for paid APIs, the budget before the first request
        cloud_video.require_key(cloud, s)
        est = sum(cloud_video.estimate_usd(cloud, sh.duration_s) for sh in shots)
        if est > s.cloud_budget_usd:
            raise ValueError(f"{cloud.label}: {len(shots)} clips would cost about ${est:.2f}, over the "
                             f"${s.cloud_budget_usd:.2f} per-job budget (Settings). Raise it or pick fewer shots.")
    else:
        await llm_choice.free_local()
    done = 0

    async def one(shot: Shot, server) -> None:
        nonlocal done
        n = shots.index(shot) + 1
        where = f" on {server.label}" if server else ""
        if cloud:
            frames, fps = None, None
            cost = f", ~${cloud_video.estimate_usd(cloud, shot.duration_s):.2f}" if cloud.usd_per_s else ""
            label = (f"Clip {shot.id} ({n}/{len(shots)}, {cloud.label}{where}, "
                     f"{cloud_video.pick_duration(cloud, shot.duration_s)}s{cost})")
        else:
            frames, fps = clip_frames(shot.duration_s, key), VIDEO_MODELS[key].fps
            label = f"Clip {shot.id} ({n}/{len(shots)}, {VIDEO_MODELS[key].label}, {frames} frames)"

        async def tick(elapsed, label=label):
            await progress(f"{label} {elapsed:.0f}s", done / len(shots))

        await progress(label, done / len(shots))
        seed = new_seed()
        rel = f"clips/{shot.id}_{key}_{seed}.mp4"
        with metrics.timed("clips", project.id, model=key, item=shot.id, frames=frames, fps=fps, seed=seed) as m:
            info = await render_clip(project, shot, key, comfy, rel, on_tick=tick, seed=seed, server=server)
            m["render_s"] = info["seconds"]
            if cloud:
                m.update(provider=cloud.provider, usd=info["usd"], clip_s=info["duration"])
                if server:
                    m["server"] = server.id
        shot.clip, shot.clip_seed, shot.clip_model = rel, seed, key
        shot.clip_offset_s, shot.clip_audio = None, False
        storage.save(project)
        done += 1

    # one worker per inference server (shots render in parallel), otherwise one at a time
    await cloud_video.run_pool(cloud_video.workers(cloud, s) if cloud else [None], shots, one)
