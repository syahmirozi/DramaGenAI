"""Stage 2: character reference portraits and per-shot keyframes (SDXL + IPAdapter),
checked by qwen2.5vl and regenerated when they score low."""
from __future__ import annotations

import base64
import logging
import re
from typing import Optional

from pydantic import BaseModel, Field

from .. import config, metrics, storage, workflows
from ..comfy_client import Comfy
from ..ollama_client import LLMError, Ollama
from ..schemas import Character, Project, Scene, Shot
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


def shot_prompt(shot: Shot, scene: Scene, chars: dict[str, Character], style: str) -> str:
    present = [chars[i] for i in shot.characters if i in chars]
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
        parts.append(f"the {age_noun(c)}{where}: {c.appearance}, wearing {c.wardrobe}")
    parts.append(f"setting: {scene.location}, {scene.time_of_day}, {scene.mood} mood")
    return ". ".join(p.strip().rstrip(".") for p in parts if p)


# ---------- QC ----------

class QCResult(BaseModel):
    score: int = Field(ge=1, le=10, description="1-10 overall usability for this shot")
    people_count: int
    problems: list[str] = Field(default_factory=list)


async def qc_image(vl: Ollama, image_path, expected: str, n_people: int) -> QCResult:
    b64 = base64.b64encode(image_path.read_bytes()).decode()
    prompt = (
        "You check AI-generated film frames for a short drama.\n"
        f"Intended shot: {expected}\nExpected number of clearly visible people: {n_people}\n\n"
        "Score 1-10 how usable this frame is. Deduct heavily for: wrong number of people, deformed faces "
        "or hands, extra limbs, text or watermarks, collage or split screen, or a frame that does not "
        "match the intended shot. List concrete problems."
    )
    try:
        r, _ = await vl.chat_json([{"role": "user", "content": prompt, "images": [b64]}], QCResult,
                                  temperature=0.1, keep_alive="5m", num_ctx=4096)
        return r
    except LLMError as exc:
        log.warning("QC failed for %s: %s", image_path.name, exc)
        return QCResult(score=config.QC_MIN_SCORE, people_count=n_people, problems=["QC unavailable"])


# ---------- stages ----------

async def generate_portraits(project: Project, char_ids: Optional[list[str]] = None, *,
                             comfy: Optional[Comfy] = None, progress: Progress = noop_progress,
                             only_missing: bool = False) -> None:
    story = require_story(project)
    comfy = comfy or Comfy()
    pdir = storage.project_dir(project.id)
    targets = [c for c in story.characters
               if (char_ids is None or c.id in char_ids) and not (only_missing and c.portrait)]
    for i, c in enumerate(targets):
        await progress(f"Portrait {c.name} ({i + 1}/{len(targets)})", i / max(1, len(targets)))
        seed = new_seed()
        wf = workflows.portrait(project.style, portrait_prompt(c, project.style), seed,
                                f"dramagen/{project.id}/portrait_{c.id}")
        rel = f"characters/{c.id}_{seed}.png"
        with metrics.timed("portraits", project.id, model=checkpoint(project.style), item=c.id, seed=seed):
            files = await comfy.run(wf)
            await comfy.download(files[0], pdir / rel)
        c.portrait, c.portrait_seed = rel, seed
        storage.save(project)


async def _render_keyframe(project: Project, shot: Shot, scene: Scene, chars, comfy: Comfy, refs: dict,
                           rnd: int = 0) -> tuple:
    seed = new_seed()
    shot_refs = [refs[c] for c in shot.characters if c in refs][:3]
    wf = workflows.keyframe(project.style, shot_prompt(shot, scene, chars, project.style), seed,
                            f"dramagen/{project.id}/kf_{shot.id}", shot_refs)
    rel = f"keyframes/{shot.id}_{seed}.png"
    with metrics.timed("keyframes", project.id, model=checkpoint(project.style), item=shot.id,
                       round=rnd, seed=seed, refs=len(shot_refs)):
        files = await comfy.run(wf)
        await comfy.download(files[0], storage.project_dir(project.id) / rel)
    return rel, seed


async def generate_keyframes(project: Project, shot_ids: Optional[list[str]] = None, *,
                             comfy: Optional[Comfy] = None, vl: Optional[Ollama] = None,
                             progress: Progress = noop_progress, qc: bool = True) -> None:
    story = require_story(project)
    comfy = comfy or Comfy()
    vl = vl or Ollama(model=config.VISION_MODEL)
    pdir = storage.project_dir(project.id)
    chars = char_map(project)
    scene_of = {s.id: sc for sc in story.scenes for s in sc.shots}
    shots = pick_shots(project, shot_ids)

    await Ollama().unload()  # free the script model's VRAM for SDXL
    needed = {c for s in shots for c in s.characters}
    if any(not chars[c].portrait for c in needed if c in chars):
        await generate_portraits(project, list(needed), comfy=comfy, only_missing=True,
                                 progress=lambda m, p: progress(m, 0.1 * p))
    refs = {cid: await comfy.upload(pdir / chars[cid].portrait, f"{project.id}_{cid}.png")
            for cid in needed if cid in chars and chars[cid].portrait}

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
            rel, seed = await _render_keyframe(project, shot, scene_of[shot.id], chars, comfy, refs, rnd)
            candidates[shot.id].append([rel, seed, None])
            if not qc:
                shot.keyframe, shot.keyframe_seed, shot.clip = rel, seed, None
                shot.qc_score = shot.qc_notes = None
                storage.save(project)
        if not qc:
            break
        await comfy.free()
        for i, shot in enumerate(pending):
            await progress(f"Checking {shot.id} ({i + 1}/{len(pending)})", base + span * (0.7 + 0.3 * i / len(pending)))
            cand = candidates[shot.id][-1]
            with metrics.timed("qc", project.id, model=config.VISION_MODEL, item=shot.id, round=rnd) as m:
                cand[2] = await qc_image(vl, pdir / cand[0], shot.visual, len(shot.characters))
                m["score"] = cand[2].score
                if cand[2].problems == ["QC unavailable"]:
                    m["fallback"] = True
        await Ollama(model=config.VISION_MODEL).unload()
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
