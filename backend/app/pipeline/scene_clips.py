"""Scene mode (cloud): one multi-shot clip per scene, or per chunk of it up to the model's max length,
with the characters' reference sheets attached and the dialogue spoken by the model (lip-synced).

- Kling 3 (image-to-video): start image = the chunk's first keyframe; each person is an `element`
  (frontal = sheet face, references = sheet front/back), named @Element1.. in the prompts; one
  `multi_prompt` entry per shot with its length.
- Seedance 2.0 (reference-to-video): up to 9 `image_urls` (@Image1..): the opening keyframe, each person's
  sheet front view and the location plate; the shots go into one prompt with their timings.
- MiniMax H3 / FastH3 Omni on the user's vLLM-Omni server (Ref2VA): the same references as uploads,
  named "Picture 1.." in the prompt; sound and speech come from the prompt text. Chunks render in
  parallel when the model is enabled on several servers.

Afterwards every shot of the chunk points at its window of the clip (`clip` + `clip_offset_s`), shot
lengths become whole seconds (the windows the model was asked for), and `clip_audio` tells assembly to
use the clip's own sound instead of the Kokoro voices.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

import httpx

from .. import cloud_video, metrics, settings_store, storage
from ..schemas import Character, CloudVideoModel, Project, Scene, Shot
from .common import Progress, char_map, new_seed, noop_progress, require_story
from .sheets import look_of
from .visuals import age_noun

log = logging.getLogger(__name__)

MAX_ELEMENTS = 4      # Kling: people per request (each with up to 3 images)
MAX_IMAGES = 9        # Seedance reference-to-video
STYLE_LINE = {"anime": "Anime style, cinematic lighting, vertical 9:16 frame.",
              "realistic": "Photorealistic cinematic film, natural skin, vertical 9:16 frame."}
NEGATIVE = "blur, distort, low quality, subtitles, text, watermark, extra people, deformed hands"


def shot_seconds(shot: Shot) -> int:
    return max(1, round(shot.duration_s))


def chunks(scene: Scene, max_s: int) -> list[list[Shot]]:
    """Consecutive shots grouped so each group fits one clip."""
    out, cur, t = [], [], 0
    for sh in scene.shots:
        d = shot_seconds(sh)
        if cur and t + d > max_s:
            out.append(cur)
            cur, t = [], 0
        cur.append(sh)
        t += d
    if cur:
        out.append(cur)
    return out


def chunk_seconds(m: CloudVideoModel, shots: list[Shot]) -> tuple[list[int], int]:
    """Per-shot whole seconds and the requested total (padded up to the model's minimum)."""
    durs = [shot_seconds(s) for s in shots]
    total = max(min(m.durations), sum(durs))
    durs[-1] += total - sum(durs)
    return durs, min(total, max(m.durations))


def cast_of(shots: list[Shot], chars: dict[str, Character], limit: int) -> list[Character]:
    seen = []
    for sh in shots:
        for cid in sh.characters:
            if cid in chars and chars[cid] not in seen:
                seen.append(chars[cid])
    return seen[:limit]


def named(text: str, chars: dict[str, Character], tok: dict[str, str]) -> str:
    """Names -> reference tokens (@Element1) for people with references, else a plain description."""
    for c in chars.values():
        for name in {c.name, c.name.split()[0], c.id}:
            rep = tok.get(c.id) or f"the {age_noun(c)}"
            text = re.sub(rf"\b{re.escape(name)}\b('s)?", lambda mm, r=rep: r + (mm.group(1) or ""), text)
    return text


def shot_text(shot: Shot, chars: dict[str, Character], tok: dict[str, str]) -> str:
    parts = [f"{shot.shot_type.capitalize()}: {named(shot.visual, chars, tok)}", named(shot.motion, chars, tok)]
    for ln in shot.dialogue:
        if ln.character_id in chars:
            who = tok.get(ln.character_id) or chars[ln.character_id].name
            parts.append(f'{who} says ({ln.emotion}): "{ln.text}"')
        else:
            parts.append(f'A narrator says in voice-over ({ln.emotion}): "{ln.text}"')
    return ". ".join(p.strip().rstrip(".") for p in parts if p) + "."


def ref_paths(project: Project, scene: Scene, c: Character) -> list[Path]:
    """Sheet views for this person's look in the scene: face, front, back (whatever exists)."""
    pdir = storage.project_dir(project.id)
    look = look_of(c, scene.looks.get(c.id))
    rels = [look.sheet.get(v) for v in ("face", "front", "back")]
    if not rels[0] and look.id == "default":
        rels[0] = c.portrait
    return [pdir / r for r in rels if r and (pdir / r).is_file()]


def location_plate(project: Project, scene: Scene) -> Optional[Path]:
    if not (project.series_id and scene.location_id):
        return None
    loc = next((x for x in storage.load_series(project.series_id).locations if x.id == scene.location_id), None)
    if not (loc and loc.plate):
        return None
    p = storage.series_dir(project.series_id) / loc.plate
    return p if p.is_file() else None


async def build_request(c: httpx.AsyncClient, key: str, m: CloudVideoModel, project: Project, scene: Scene,
                        shots: list[Shot], seed: Optional[int] = None) -> tuple[dict, int]:
    """(request body, clip seconds) for one chunk."""
    chars = char_map(project)
    pdir = storage.project_dir(project.id)
    durs, total = chunk_seconds(m, shots)
    cache: dict[Path, str] = {}

    async def url(p: Path) -> str:
        if p not in cache:
            cache[p] = await cloud_video.image_ref(c, m.provider, key, p)
        return cache[p]

    style = STYLE_LINE.get(project.style, STYLE_LINE["realistic"])
    start = pdir / shots[0].keyframe if shots[0].keyframe and (pdir / shots[0].keyframe).is_file() else None
    if m.scene_adapter == "kling3":
        if not start:
            raise ValueError(f"{shots[0].id} has no keyframe; Kling starts each scene clip from it")
        elements, tok = [], {}
        for person in cast_of(shots, chars, MAX_ELEMENTS):
            paths = ref_paths(project, scene, person)
            if not paths:
                continue
            elements.append({"frontal_image_url": await url(paths[0]),
                             "reference_image_urls": [await url(p) for p in (paths[1:] or paths[:1])][:3]})
            tok[person.id] = f"@Element{len(elements)}"
        data = {m.image_field: await url(start), "duration": str(total), "negative_prompt": NEGATIVE,
                "multi_prompt": [{"prompt": f"{style} {shot_text(sh, chars, tok)}", "duration": str(d)}
                                 for sh, d in zip(shots, durs)], **m.extra}
        if elements:
            data["elements"] = elements
        return data, total

    if m.scene_adapter == "h3_ref" and m.extra.get("extra_params", {}).get("task") == "fl2va":
        # base H3 with only its FL2VA partition: the chunk's first keyframe is the first frame, no other refs
        if not start:
            raise ValueError(f"{shots[0].id} has no keyframe; {m.label} starts each scene clip from it")
        lines, t = [style, f"Setting: {scene.location}, {scene.time_of_day}, {scene.mood} mood."], 0
        for i, (sh, d) in enumerate(zip(shots, durs), 1):
            lines.append(f"Shot {i} ({t}-{t + d}s), hard cut: {shot_text(sh, chars, {})}")
            t += d
        data = {"prompt": " ".join(lines), (m.duration_field or "duration"): str(total), **m.extra,
                m.image_field: await url(start)}
        if m.seed_field and seed is not None:
            data[m.seed_field] = seed % 2**31
        return data, total

    # seedance2_ref / h3_ref: everything is a numbered reference image (@Image1 / Picture 1)
    h3 = m.scene_adapter == "h3_ref"
    ref = (lambda n: f"Picture {n}") if h3 else (lambda n: f"@Image{n}")
    images, tok, lines = [], {}, [style]
    if start:
        images.append(await url(start))
        lines.append(f"The video opens on {ref(len(images))} (same people, place and framing).")
    for person in cast_of(shots, chars, MAX_IMAGES - len(images) - 1):
        paths = ref_paths(project, scene, person)
        if paths:
            images.append(await url(paths[1] if len(paths) > 1 else paths[0]))  # front view: outfit + hair
            tok[person.id] = f"the {age_noun(person)} from {ref(len(images))}" if h3 else ref(len(images))
    plate = location_plate(project, scene)
    if plate and len(images) < MAX_IMAGES:
        images.append(await url(plate))
        lines.append(f"Setting: {scene.location}, as in {ref(len(images))}, {scene.time_of_day}.")
    else:
        lines.append(f"Setting: {scene.location}, {scene.time_of_day}, {scene.mood} mood.")
    if h3 and not images:
        raise ValueError(f"{m.label} needs a reference: give {shots[0].id} a keyframe or its people a sheet")
    t = 0
    for i, (sh, d) in enumerate(zip(shots, durs), 1):
        lines.append(f"Shot {i} ({t}-{t + d}s), hard cut: {shot_text(sh, chars, tok)}")
        t += d
    data = {"prompt": " ".join(lines), (m.duration_field or "duration"): str(total), **m.extra}
    if m.seed_field and seed is not None:
        data[m.seed_field] = seed % 2**31
    if images:
        data[m.image_field] = images
    return data, total


def plan(project: Project, m: CloudVideoModel, shot_ids: Optional[list[str]] = None) -> list[tuple[Scene, list[Shot]]]:
    """The chunks that contain any wanted shot (a whole chunk is re-rendered together)."""
    wanted = set(shot_ids) if shot_ids is not None else None
    out = []
    for sc in require_story(project).scenes:
        for ch in chunks(sc, m.max_scene_s):
            if wanted is None or any(s.id in wanted for s in ch):
                out.append((sc, ch))
    return out


def estimate_usd(m: CloudVideoModel, todo: list[tuple[Scene, list[Shot]]]) -> float:
    return round(sum(m.usd_per_s * chunk_seconds(m, ch)[1] for _, ch in todo), 2)


async def generate(project: Project, m: CloudVideoModel, shot_ids: Optional[list[str]] = None, *,
                   progress: Progress = noop_progress) -> None:
    todo = plan(project, m, shot_ids)
    if not todo:
        raise ValueError("no shots to render")
    s = settings_store.load()
    key = cloud_video.require_key(m, s)
    est = estimate_usd(m, todo)
    if est > s.cloud_budget_usd:
        raise ValueError(f"{m.label}: {len(todo)} scene clips would cost about ${est:.2f}, over the "
                         f"${s.cloud_budget_usd:.2f} per-job budget (Settings). Raise it or pick fewer shots.")
    pdir = storage.project_dir(project.id)
    done = 0
    async with httpx.AsyncClient(timeout=120) as c:
        async def one(chunk: tuple[Scene, list[Shot]], server) -> None:
            nonlocal done
            scene, shots = chunk
            where = f" on {server.label}" if server else ""
            label = (f"Scene clip {scene.id} {shots[0].id}–{shots[-1].id} "
                     f"({todo.index(chunk) + 1}/{len(todo)}, {m.label}{where})")

            async def tick(elapsed, label=label):
                await progress(f"{label} {elapsed:.0f}s", done / len(todo))

            await progress(label, done / len(todo))
            seed = new_seed()
            data, total = await build_request(c, key, m, project, scene, shots, seed)
            rel = f"clips/{scene.id}_{shots[0].id}-{shots[-1].id}_{m.key}_{seed}.mp4"
            extra = {"server": server.id} if server else {}
            with metrics.timed("clips", project.id, model=m.key, item=f"{scene.id}:{shots[0].id}-{shots[-1].id}",
                               provider=m.provider, shots=len(shots), clip_s=total,
                               usd=round(m.usd_per_s * total, 3), seed=seed, **extra):
                await cloud_video.submit(c, m, data, key, pdir / rel, tick, server)
            durs, _ = chunk_seconds(m, shots)
            offset = 0.0
            speaks = bool(m.audio and data.get("generate_audio", m.extra.get("generate_audio", True)))
            for sh, d in zip(shots, durs):
                sh.clip, sh.clip_seed, sh.clip_model = rel, seed, m.key
                sh.clip_offset_s, sh.clip_audio = offset, speaks
                sh.duration_s = float(min(d, max(0.0, total - offset)) or d)
                offset += d
            storage.save(project)
            done += 1

        # one worker per inference server (chunks render in parallel), otherwise one at a time
        await cloud_video.run_pool(cloud_video.workers(m, s), todo, one)
    await progress("Scene clips ready", 1.0)
