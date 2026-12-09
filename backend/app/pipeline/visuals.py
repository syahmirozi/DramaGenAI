"""Stage 2: character reference portraits and per-shot keyframes (SDXL + IPAdapter),
checked by a vision model (local qwen2.5vl or one on an inference server) and regenerated when they score low."""
from __future__ import annotations

import base64
import logging
import re
import subprocess
from pathlib import Path
from typing import Optional

import httpx
import numpy as np
from pydantic import BaseModel, Field

from .. import config, llm as llm_choice, metrics, server_media, settings_store, storage, workflows
from ..comfy_client import Comfy
from ..ollama_client import LLMError, Ollama
from ..schemas import Character, Project, Scene, Shot
from . import formats
from .assemble import find_tool
from .common import Progress, char_map, new_seed, noop_progress, pick_shots, require_story

log = logging.getLogger(__name__)


def checkpoint(style: str) -> str:
    """SDXL checkpoint used for a style (for metrics)."""
    preset = workflows.STYLES.get(style)
    return preset.checkpoint if preset else f"sdxl:{style}"


# ---------- prompt building ----------

def age_noun(c: Character) -> str:
    noun = "woman" if c.gender == "female" else "man"
    if c.age < 18:
        return "teenage girl" if c.gender == "female" else "teenage boy"
    if c.age < 35:
        return f"young {noun}"
    if c.age < 55:
        return f"middle-aged {noun}"
    return f"older {noun}"


def portrait_prompt(c: Character, style: str) -> str:
    if style == "anime":
        tag = "1girl" if c.gender == "female" else "1boy"
        return (f"{tag}, solo, upper body, {c.appearance}, wearing {c.wardrobe}, looking at viewer, "
                f"neutral expression, simple background, white background")
    return (f"waist-up portrait of a {c.age}-year-old {age_noun(c)}, {c.appearance}, wearing {c.wardrobe}, "
            f"neutral expression, looking at the camera, plain light grey studio backdrop, soft even lighting")


def _replace_names(text: str, chars: list[Character]) -> str:
    """SDXL doesn't know our characters' names; swap them for visual descriptors."""
    for c in chars:
        for name in {c.name, c.name.split()[0], c.id}:  # the LLM sometimes writes ids ("c2 looks at c1")
            text = re.sub(rf"\b{re.escape(name)}\b('s)?", lambda m, c=c: f"the {age_noun(c)}" + (m.group(1) or ""),
                          text)
    return text


def product_phrase(brief) -> str:
    """How an ad's product is named in a text-only image prompt."""
    if not brief or not (brief.product or brief.description):
        return ""
    desc = f" ({brief.description})" if brief.description else ""
    return f"the product{' ' + brief.product if brief.product else ''}{desc}, clearly visible, sharp product detail"


def shot_prompt(shot: Shot, scene: Scene, chars: dict[str, Character], style: str, *,
                lean: bool = False, location_tags: str = "", product: str = "") -> str:
    """Global keyframe prompt. lean: people are described by region prompts (sheets.person_prompt),
    so only their position stays here and the prompt stays short enough for CLIP to follow."""
    present = [chars[i] for i in shot.characters if i in chars][:3] if lean else \
        [chars[i] for i in shot.characters if i in chars]
    visual = _replace_names(shot.visual, list(chars.values()))
    parts = []
    if style == "anime":
        n = len(present)
        if n:
            girls = sum(c.gender == "female" for c in present)
            boys = n - girls
            tags = ([f"{girls}girl{'s' if girls > 1 else ''}"] if girls else []) + \
                   ([f"{boys}boy{'s' if boys > 1 else ''}"] if boys else [])
            parts.append(", ".join(tags))
        else:
            parts.append("no humans, scenery")
    parts.append(f"{shot.shot_type}, vertical frame")
    parts.append(visual)
    for i, c in enumerate(present):
        where = ""
        if len(present) == 2:
            where = " on the left" if i == 0 else " on the right"
        elif len(present) > 2:
            where = [" on the left", " in the center", " on the right"][min(i, 2)]
        if lean:
            if where:
                parts.append(f"the {age_noun(c)}{where}")
        else:
            parts.append(f"the {age_noun(c)}{where}: {c.appearance}, wearing {c.wardrobe}")
    if shot.product and product:
        parts.append(product)
    place = f"{scene.location} ({location_tags})" if location_tags else scene.location
    parts.append(f"setting: {place}, {scene.time_of_day}, {scene.mood} mood")
    return ". ".join(p.strip().rstrip(".") for p in parts if p)


# ---------- QC ----------

PANEL_SEAM_MIN = 20.0   # seam strength that means "stacked panels"; single frames score < 20, collages 22-160
PANEL_MARGIN = 0.15     # ignore seams in the outer 15% (floor lines, edges)


def panel_seam(path: Path, w: int = 384, h: int = 672) -> tuple[float, float]:
    """Find the strongest horizontal cut in a keyframe: a row where the picture jumps across most of the
    width while the rows around it are smooth. SDXL collages stack panels top to bottom with exactly that.
    Returns (strength, position as a fraction of height)."""
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(path), "-vf", f"scale={w}:{h}",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    img = np.frombuffer(raw, np.uint8).reshape(h, w).astype(np.float32)
    jump = np.median(np.abs(np.diff(img, axis=0)), axis=1)  # median: the cut must span the width
    best, at = 0.0, 0
    for y in range(int(h * PANEL_MARGIN), int(h * (1 - PANEL_MARGIN))):
        s = float(jump[y] - np.median(np.r_[jump[y - 10:y - 2], jump[y + 3:y + 11]]))
        if s > best:
            best, at = s, y
    return best, at / h


def is_collage(path: Path) -> Optional[str]:
    """Problem text if the frame is stacked panels, else None."""
    try:
        s, at = panel_seam(path)
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        log.warning("panel check failed for %s: %s", path.name, exc)
        return None
    return f"Collage: frame split into panels (cut at {at:.0%} height)" if s >= PANEL_SEAM_MIN else None


class QCResult(BaseModel):
    score: int = Field(ge=1, le=10, description="1-10 overall usability for this shot")
    people_count: int
    panels: int = Field(default=1, ge=1, description="separate pictures the image is divided into; 1 = a single frame")
    off_model: list[str] = Field(default_factory=list,
                                 description="names of reference characters whose hair colour/style or outfit colours don't match")
    problems: list[str] = Field(default_factory=list)


def small_jpeg_b64(path: Path, width: int = 384) -> str:
    """Downscaled JPEG (base64) so reference images fit the vision model's context next to the frame."""
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(path), "-vf", f"scale={width}:-2",
                          "-q:v", "4", "-f", "image2pipe", "-vcodec", "mjpeg", "-"], capture_output=True, check=True).stdout
    return base64.b64encode(raw).decode()


async def qc_image(vl: llm_choice.LLM, image_path, expected: str, n_people: int,
                   refs: Optional[list[tuple[str, Path]]] = None) -> QCResult:
    """refs: (name, reference image) per character; the frame is checked against them (identity drift)."""
    images, ref_note = [], ""
    for name, path in refs or []:
        try:
            images.append(small_jpeg_b64(path))
            ref_note += f"Image {len(images)}: reference for {name}.\n"
        except (OSError, subprocess.CalledProcessError):
            continue
    images.append(base64.b64encode(image_path.read_bytes()).decode())
    if ref_note:
        ref_note += (f"Image {len(images)} (the last one) is the frame to check. For each reference character in the "
                     "frame, compare hair colour and style, skin tone and outfit colours with their reference; list "
                     "the names that don't match in `off_model`. Expression, pose and lighting may differ.\n")
    prompt = (
        "You check AI-generated film frames for a short drama.\n" + ref_note +
        f"Intended shot: {expected}\nExpected number of clearly visible people: {n_people}\n\n"
        "Score 1-10 how usable this frame is. Deduct heavily for: wrong number of people, deformed faces "
        "or hands, extra limbs, text or watermarks, collage or split screen, or a frame that does not "
        "match the intended shot. Count `panels`: how many separate pictures the image is divided into "
        "(comic/manga panels, stacked frames, split screen); a normal film frame is 1. List concrete problems."
    )
    try:
        r, _ = await vl.chat_json([{"role": "user", "content": prompt, "images": images}], QCResult,
                                  temperature=0.1, keep_alive="5m", num_ctx=8192 if ref_note else 4096)
        if r.panels > 1:  # unusable for video whatever the score says (the model often still gives 7)
            r.score = min(r.score, 2)
        known = {name for name, _ in refs or []}
        off = [n for n in r.off_model if n in known]
        if off:  # drifted from the sheet: below the retry threshold, so another candidate is tried
            r.score = min(r.score, config.QC_MIN_SCORE - 1)
            r.problems = [f"Off-model vs reference: {', '.join(off)}"] + r.problems
        return r
    except (LLMError, RuntimeError, httpx.HTTPError) as exc:  # bad JSON, server error or offline
        log.warning("QC failed for %s: %s", image_path.name, exc)
        return QCResult(score=config.QC_MIN_SCORE, people_count=n_people, problems=["QC unavailable"])


# ---------- stages ----------

async def generate_portraits(project: Project, char_ids: Optional[list[str]] = None, *,
                             comfy: Optional[Comfy] = None, progress: Progress = noop_progress,
                             only_missing: bool = False) -> None:
    """Character sheets for the default look (face close-up = portrait, front, back)."""
    from . import sheets
    story = require_story(project)
    targets = [(c.id, sheets.DEFAULT) for c in story.characters if char_ids is None or c.id in char_ids]
    await sheets.generate_sheets(project, targets, only_missing=only_missing, comfy=comfy, progress=progress)


def _qc_refs(chars: dict[str, Character], shot: Shot, scene: Scene, pdir: Path) -> list[tuple[str, Path]]:
    """Front view (outfit + hair) of each person's look in this scene, for the identity check."""
    from . import sheets
    out = []
    for cid in [c for c in shot.characters if c in chars][:3]:
        look = sheets.look_of(chars[cid], scene.looks.get(cid))
        rel = look.sheet.get("front") or look.sheet.get("face")
        if rel and (pdir / rel).is_file():
            out.append((chars[cid].name, pdir / rel))
    return out


def _refs_for(chars: dict[str, Character], shot: Shot, scene: Scene, refs: dict, style: str) -> tuple:
    """(face refs, body refs, region prompts) for the people in a shot, left -> right (max 3)."""
    from . import sheets
    faces, bodies, regions = [], [], []
    for cid in [c for c in shot.characters if c in chars][:3]:
        c = chars[cid]
        look = sheets.look_of(c, scene.looks.get(cid))
        faces.append(refs.get((cid, look.id, "face")))
        bodies.append(refs.get((cid, look.id, "front")))
        regions.append(sheets.person_prompt(c, look, style))
    return faces, bodies, regions


def server_shot_prompt(shot: Shot, scene: Scene, chars: dict[str, Character], style: str,
                       pics: dict[str, int], plate_pic: Optional[int], product_pic: Optional[int] = None,
                       product: str = "") -> str:
    """Keyframe prompt for a reference-editing model: people and place are "Picture n" references."""
    from .sheets import style_phrase
    present = [chars[i] for i in shot.characters if i in chars][:3]
    names = {c.id: (f"the {age_noun(c)} from Picture {pics[c.id]}" if c.id in pics else f"the {age_noun(c)}")
             for c in chars.values()}
    visual = shot.visual
    for c in chars.values():
        for name in {c.name, c.name.split()[0], c.id}:
            visual = re.sub(rf"\b{re.escape(name)}\b('s)?", lambda m, r=names[c.id]: r + (m.group(1) or ""), visual)
    parts = [style_phrase(style), f"One vertical 9:16 film frame, {shot.shot_type}", visual]
    spots = {2: [" on the left", " on the right"], 3: [" on the left", " in the center", " on the right"]}
    for i, c in enumerate(present):
        parts.append(f"{names[c.id]}{spots.get(len(present), [''])[i] if len(present) > 1 else ''}, "
                     f"wearing {c.wardrobe}")
    if product_pic:
        parts.append(f"The product from Picture {product_pic}{' (' + product + ')' if product else ''} is clearly "
                     f"visible; keep its shape, colours, label and logo exactly as in Picture {product_pic}")
    elif shot.product and product:
        parts.append(f"The product ({product}) is clearly visible")
    where = f"{scene.location}, as in Picture {plate_pic}" if plate_pic else scene.location
    parts.append(f"Setting: {where}, {scene.time_of_day}, {scene.mood} mood")
    if pics:
        parts.append("Keep every person's face, hair, skin tone and outfit exactly as in their picture")
    if not present:
        parts.append("No people in the frame")
    parts.append("A single frame, no panels, no split screen, no text")
    return ". ".join(p.strip().rstrip(".") for p in parts if p) + "."


async def _render_server_keyframe(project: Project, shot: Shot, scene: Scene, chars, rnd: int) -> tuple:
    """Reference-model keyframe (server, or Qwen-Image-Edit here): each person's sheet front view and the
    location plate (if a picture slot is left) as references."""
    from . import sheets
    pdir = storage.project_dir(project.id)
    refs, pics = [], {}
    for cid in [c for c in shot.characters if c in chars][:3]:
        look = sheets.look_of(chars[cid], scene.looks.get(cid))
        rel = look.sheet.get("front") or look.sheet.get("face") or (chars[cid].portrait if look.id == sheets.DEFAULT else None)
        if rel and (pdir / rel).is_file():
            refs.append(pdir / rel)
            pics[cid] = len(refs)
    product_pic, brief = None, formats.brief_of(project) if project.format == "ad" else None
    photo = formats.product_photo(project) if brief and shot.product else None
    if photo and len(refs) < server_media.max_refs():  # the product comes before the location plate
        refs.append(photo)
        product_pic = len(refs)
    plate_pic = None
    if project.series_id and scene.location_id and len(refs) < server_media.max_refs():
        loc = next((x for x in storage.load_series(project.series_id).locations if x.id == scene.location_id), None)
        plate = storage.series_dir(project.series_id) / loc.plate if loc and loc.plate else None
        if plate and plate.is_file():
            refs.append(plate)
            plate_pic = len(refs)
    product = " ".join(x for x in (brief.brand, brief.product) if x) if brief else ""
    prompt = server_shot_prompt(shot, scene, chars, project.style, pics, plate_pic, product_pic, product)
    for attempt in range(1 + config.PANEL_RETRIES):
        seed = new_seed()
        rel = f"keyframes/{shot.id}_{seed}.png"
        with metrics.timed("keyframes", project.id, model=server_media.image_model(), item=shot.id, round=rnd,
                           seed=seed, refs=len(refs)) as m:
            await server_media.image(prompt, pdir / rel, refs=refs, seed=seed, size=config.SERVER_SIZES["keyframe"])
            problem = is_collage(pdir / rel)
            if problem:
                m["collage"] = True
        if not problem:
            break
    return rel, seed, problem


async def _render_keyframe(project: Project, shot: Shot, scene: Scene, chars, comfy: Comfy, refs: dict,
                           rnd: int = 0, location_tags: Optional[dict] = None) -> tuple:
    """Render one keyframe; collages (stacked panels) are re-rolled right away, up to PANEL_RETRIES.
    Returns (rel, seed, problem); problem is set if the last try is still a collage."""
    if settings_store.ref_images(settings_store.load()):
        return await _render_server_keyframe(project, shot, scene, chars, rnd)
    faces, bodies, regions = _refs_for(chars, shot, scene, refs, project.style)
    prompt = shot_prompt(shot, scene, chars, project.style, lean=True,
                         location_tags=(location_tags or {}).get(scene.location_id, ""),
                         product=product_phrase(formats.brief_of(project)) if project.format == "ad" else "")
    for attempt in range(1 + config.PANEL_RETRIES):
        seed = new_seed()
        wf = workflows.keyframe(project.style, prompt, seed, f"dramagen/{project.id}/kf_{shot.id}", faces,
                                ref_start=config.KF_REF_START, regions=regions, body_refs=bodies)
        rel = f"keyframes/{shot.id}_{seed}.png"
        with metrics.timed("keyframes", project.id, model=checkpoint(project.style), item=shot.id,
                           round=rnd, seed=seed, refs=sum(1 for f in faces if f),
                           body_refs=sum(1 for b in bodies if b)) as m:
            files = await comfy.run(wf)
            await comfy.download(files[0], storage.project_dir(project.id) / rel)
            problem = is_collage(storage.project_dir(project.id) / rel)
            if problem:
                m["collage"] = True
        if not problem:
            break
        log.info("%s: collage on try %d, re-rolling", shot.id, attempt + 1)
    return rel, seed, problem


async def generate_keyframes(project: Project, shot_ids: Optional[list[str]] = None, *,
                             comfy: Optional[Comfy] = None, vl: Optional[llm_choice.LLM] = None,
                             progress: Progress = noop_progress, qc: bool = True) -> None:
    story = require_story(project)
    comfy = comfy or Comfy()
    vl = vl or llm_choice.vision_llm()
    local_vl = isinstance(vl, Ollama)  # shares the GPU with SDXL; a server's model doesn't
    pdir = storage.project_dir(project.id)
    chars = char_map(project)
    scene_of = {s.id: sc for sc in story.scenes for s in sc.shots}
    shots = pick_shots(project, shot_ids)

    from . import sheets
    await llm_choice.free_local()  # free the local LLMs' VRAM for SDXL
    looks_used = {(cid, scene_of[s.id].looks.get(cid, sheets.DEFAULT))
                  for s in shots for cid in s.characters if cid in chars}
    if not project.series_id:  # episodes got theirs from the series (sheets.ensure_episode_refs)
        await sheets.generate_sheets(project, sorted(looks_used), only_missing=True, comfy=comfy,
                                     progress=lambda m, p: progress(m, 0.1 * p))
    refs = {}
    server = settings_store.ref_images(settings_store.load())  # references go with each request instead of to ComfyUI
    for cid, lid in ([] if server else looks_used):
        look = sheets.look_of(chars[cid], lid)
        face = look.sheet.get("face") or (chars[cid].portrait if look.id == sheets.DEFAULT else None)
        for view, rel in (("face", face), ("front", look.sheet.get("front"))):
            if rel and (pdir / rel).is_file():
                refs[(cid, look.id, view)] = await comfy.upload(pdir / rel, f"{project.id}_{cid}_{look.id}_{view}.png")
    location_tags = {}
    if project.series_id:
        location_tags = {loc.id: loc.tags for loc in storage.load_series(project.series_id).locations}

    # candidates[shot_id] = list of (rel, seed, qc)
    candidates: dict[str, list] = {s.id: [] for s in shots}
    pending = list(shots)
    rounds = 1 + (config.QC_RETRIES if qc else 0)
    for rnd in range(rounds):
        if not pending:
            break
        base = 0.1 + 0.9 * rnd / rounds
        span = 0.9 / rounds
        for i, shot in enumerate(pending):
            label = "Keyframe" if rnd == 0 else f"Retry {rnd}"
            await progress(f"{label} {shot.id} ({i + 1}/{len(pending)})", base + span * 0.7 * i / len(pending))
            rel, seed, problem = await _render_keyframe(project, shot, scene_of[shot.id], chars, comfy, refs, rnd,
                                                        location_tags)
            candidates[shot.id].append([rel, seed, None, problem])
            if not qc:
                shot.keyframe, shot.keyframe_seed, shot.clip = rel, seed, None
                shot.qc_score = shot.qc_notes = None
                storage.save(project)
        if not qc:
            break
        if local_vl:
            await comfy.free()
        for i, shot in enumerate(pending):
            await progress(f"Checking {shot.id} ({i + 1}/{len(pending)})", base + span * (0.7 + 0.3 * i / len(pending)))
            cand = candidates[shot.id][-1]
            with metrics.timed("qc", project.id, model=getattr(vl, "model", config.VISION_MODEL), item=shot.id,
                               round=rnd) as m:
                cand[2] = await qc_image(vl, pdir / cand[0], shot.visual, len(shot.characters),
                                         _qc_refs(chars, shot, scene_of[shot.id], pdir))
                if cand[3]:  # pixel check found panels: never prefer it over a single frame
                    cand[2].score, cand[2].problems = 1, [cand[3]] + cand[2].problems
                m["score"] = cand[2].score
                if cand[2].problems == ["QC unavailable"]:
                    m["fallback"] = True
        if local_vl:
            await vl.unload()
        # keep the best candidate so far on each shot
        for shot in pending:
            best = max(candidates[shot.id], key=lambda c: c[2].score)
            shot.keyframe, shot.keyframe_seed = best[0], best[1]
            shot.qc_score = best[2].score
            shot.qc_notes = "; ".join(best[2].problems)[:500] or None
            shot.clip = None  # keyframe changed, old clip no longer matches
        storage.save(project)
        pending = [s for s in pending if s.qc_score < config.QC_MIN_SCORE]
    if pending:
        log.info("shots below QC threshold after retries: %s", [s.id for s in pending])
