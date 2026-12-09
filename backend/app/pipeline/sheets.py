"""Reference sheets: build every character look and location once, reuse it in every shot.

Per character look: a face close-up (the identity anchor, also the `portrait`), a full-body front view
rendered from that face, a back view rendered from the front, and the three side by side (`sheet`).
Per location: an empty wide plate. Both get short image-model tags (one LLM call) that keyframes put
first in their prompts, per person in that person's region.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Union

import httpx
from pydantic import BaseModel

from .. import config, llm as llm_choice, metrics, prompts, server_media, settings_store, storage, workflows
from ..comfy_client import Comfy
from ..ollama_client import LLMError, Ollama, free_comfy
from ..schemas import Character, Location, Look, Project, Series
from .assemble import find_tool
from .common import Progress, new_seed, noop_progress
from .visuals import age_noun

log = logging.getLogger(__name__)

DEFAULT = "default"
VIEWS = ("face", "front", "back")
SHEET_H = 1216
Owner = Union[Series, Project]


# ---------- looks ----------

def default_look(c: Character) -> Look:
    return Look(id=DEFAULT, name="Default", wardrobe=c.wardrobe, outfit_tags=c.outfit_tags,
                sheet=dict(c.sheet), sheet_seed=c.sheet_seed)


def looks_of(c: Character) -> list[Look]:
    return [default_look(c), *c.looks]


def look_of(c: Character, look_id: Optional[str]) -> Look:
    return next((lk for lk in looks_of(c) if lk.id == (look_id or DEFAULT)), default_look(c))


def _split(text: str, limit: int) -> str:
    """Fallback tags from a prose description: its comma/period-separated phrases."""
    parts = [p.strip(" .").lower() for p in re.split(r"[,.;]", text) if p.strip(" .")]
    return ", ".join(parts[:limit])


def body_tags(c: Character, look: Look) -> str:
    if look.body_tags:
        return look.body_tags
    if look.appearance:  # age/appearance override without tags yet
        return _split(look.appearance, 10)
    return c.body_tags or _split(c.appearance, 10)


def outfit_tags(c: Character, look: Look) -> str:
    return look.outfit_tags or (c.outfit_tags if look.id == DEFAULT else "") or _split(look.wardrobe, 8)


def person_tag(c: Character, style: str) -> str:
    if style == "anime":
        return "1girl" if c.gender == "female" else "1boy"
    return f"a {age_noun(c)}"


def person_prompt(c: Character, look: Look, style: str) -> str:
    """Region prompt for one person in a keyframe."""
    return f"{person_tag(c, style)}, {body_tags(c, look)}, {outfit_tags(c, look)}"


def view_prompt(c: Character, look: Look, style: str, view: str) -> str:
    body, outfit = body_tags(c, look), outfit_tags(c, look)
    if style == "anime":
        frame = {"face": "portrait, close-up, face focus, looking at viewer",
                 "front": "full body, standing, front view, arms at sides, looking at viewer",
                 "back": "full body, standing, from behind, back view"}[view]
        return f"{person_tag(c, style)}, solo, {frame}, {body}, {outfit}, neutral expression, simple background, white background"
    frame = {"face": "close-up head and shoulders portrait, looking at the camera",
             "front": "full body photo, standing, front view, arms relaxed, looking at the camera",
             "back": "full body photo, standing, seen from behind, back view"}[view]
    return (f"{frame}, a {c.age}-year-old {age_noun(c)}, {body}, wearing {outfit}, neutral expression, "
            "plain light grey studio backdrop, soft even lighting")


# ---------- server mode prompts (natural language for vLLM-Omni image models) ----------

STYLE_PHRASE = {"anime": "Anime illustration, clean line art, cel shading, vivid colours",
                "realistic": "Photorealistic cinematic photo, natural skin texture, 35mm lens"}


def style_phrase(style: str) -> str:
    return STYLE_PHRASE.get(style, STYLE_PHRASE["realistic"])


def server_view_prompt(c: Character, look: Look, style: str, view: str) -> str:
    """face: text only; front: edit with the face as Picture 1; back: edit with the front view as Picture 1."""
    who = f"a {c.age}-year-old {age_noun(c)}, {look.appearance or c.appearance}"
    backdrop = "Plain light grey studio background, soft even lighting, the whole figure in frame."
    if view == "face":
        return (f"{style_phrase(style)}. Character reference portrait: close-up head and shoulders of {who}, "
                f"wearing {look.wardrobe or c.wardrobe}. Neutral expression, looking at the camera. "
                "Plain light grey background, soft even lighting.")
    if view == "front":
        return (f"{style_phrase(style)}. The same person as Picture 1 (same face, hair, skin tone and age), full body, "
                f"standing, front view, arms relaxed, looking at the camera, wearing {look.wardrobe or c.wardrobe}. "
                + backdrop)
    return (f"{style_phrase(style)}. The same person in the same outfit as Picture 1, full body, standing, "
            "seen from behind, back view. " + backdrop)


def server_plate_prompt(loc: Location, style: str) -> str:
    return (f"{style_phrase(style)}. Empty location, wide establishing shot, nobody in the frame: "
            f"{loc.description or loc.name}. Natural light, vertical frame.")


# ---------- tags (LLM) ----------

class CharTags(BaseModel):
    id: str
    body_tags: str
    outfit_tags: str


class LocTags(BaseModel):
    id: str
    tags: str


class VisualTagsDraft(BaseModel):
    characters: list[CharTags]
    locations: list[LocTags]


STYLE_NOTES = {
    "anime": ("an anime SDXL model trained on Danbooru tags",
              "Use Danbooru-style tags, lowercase, comma-separated (e.g. `long hair, brown hair, blue eyes, red cloak`)."),
    "realistic": ("a photorealistic SDXL model",
                  "Use short visual phrases, comma-separated (e.g. `shoulder-length auburn hair, green eyes, freckles`)."),
}


def _chars_of(owner: Owner) -> list[Character]:
    if isinstance(owner, Series):
        return owner.characters
    return owner.story.characters if owner.story else []


def _dir(owner: Owner) -> Path:
    return storage.series_dir(owner.id) if isinstance(owner, Series) else storage.project_dir(owner.id)


def _save(owner: Owner) -> None:
    storage.save_series(owner) if isinstance(owner, Series) else storage.save(owner)


def _tag_targets(owner: Owner, force: bool) -> tuple[list[tuple[str, Character, Look]], list[Location]]:
    looks = []
    for c in _chars_of(owner):
        if force or not (c.body_tags and c.outfit_tags):
            looks.append((c.id, c, default_look(c)))
        for lk in c.looks:
            if force or not lk.outfit_tags or (lk.appearance and not lk.body_tags):
                looks.append((f"{c.id}.{lk.id}", c, lk))
    locs = [loc for loc in getattr(owner, "locations", []) if force or not loc.tags]
    return looks, locs


def tag_llm():
    """The script LLM (tests replace this)."""
    from .script import script_llm  # late: script imports visuals
    return script_llm()


async def ensure_tags(owner: Owner, llm=None, *, force: bool = False, progress: Progress = noop_progress) -> bool:
    """Fill missing body/outfit/location tags with one LLM call. Returns True if anything changed.
    Falls back to phrases from the descriptions when the LLM fails (tags are an improvement, not a must)."""
    from .script import _ask
    looks, locs = _tag_targets(owner, force)
    if not looks and not locs:
        return False
    llm = llm or tag_llm()
    if isinstance(llm, Ollama):
        await free_comfy()
    note, rule = STYLE_NOTES.get(owner.style, STYLE_NOTES["realistic"])
    chars = "\n".join(f"{key} | {c.age} | {c.gender} | {lk.appearance or c.appearance} | {lk.wardrobe}"
                      for key, c, lk in looks) or "(none)"
    places = "\n".join(f"{loc.id} | {loc.name} | {loc.description or loc.name}" for loc in locs) or "(none)"
    prompt = prompts.load("visual_tags").format(style_note=note, tag_rule=rule, characters=chars, locations=places)
    want_c, want_l = {k for k, _, _ in looks}, {loc.id for loc in locs}

    def check(d: VisualTagsDraft) -> list[str]:
        missing = (want_c - {t.id for t in d.characters}) | (want_l - {t.id for t in d.locations})
        return [f"missing entries for ids: {', '.join(sorted(missing))}"] if missing else []

    try:
        with metrics.timed("tags", owner.id, model=getattr(llm, "model", "llm"), items=len(want_c) + len(want_l)):
            d = await _ask(llm, prompt, VisualTagsDraft, check, "visual tags", progress, 0.05)
        got_c, got_l = {t.id: t for t in d.characters}, {t.id: t.tags for t in d.locations}
    except (LLMError, RuntimeError, ValueError, OSError, httpx.HTTPError) as exc:  # bad JSON, 500, no key, offline
        log.warning("visual tags failed, using descriptions: %s", exc)
        got_c, got_l = {}, {}
    for key, c, lk in looks:
        t = got_c.get(key)
        body = t.body_tags.strip() if t else _split(lk.appearance or c.appearance, 10)
        outfit = t.outfit_tags.strip() if t else _split(lk.wardrobe, 8)
        if lk.id == DEFAULT:
            c.body_tags, c.outfit_tags = body, outfit
        else:
            target = next(x for x in c.looks if x.id == lk.id)
            target.outfit_tags = outfit
            if lk.appearance:
                target.body_tags = body
    for loc in locs:
        loc.tags = (got_l.get(loc.id) or _split(loc.description or loc.name, 10)).strip()
    _save(owner)
    return True


# ---------- character sheets ----------

def compose_sheet(paths: list[Path], dest: Path) -> bool:
    """Face, front and back side by side at one height (for the UI and cloud reference inputs)."""
    inputs = [a for p in paths for a in ("-i", str(p))]
    scaled = "".join(f"[{i}]scale=-2:{SHEET_H}[v{i}];" for i in range(len(paths)))
    stack = "".join(f"[v{i}]" for i in range(len(paths))) + f"hstack=inputs={len(paths)}"
    try:
        subprocess.run([find_tool("ffmpeg"), "-y", "-v", "error", *inputs, "-filter_complex", scaled + stack,
                        "-frames:v", "1", str(dest)], capture_output=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError) as exc:
        log.warning("sheet composite failed for %s: %s", dest.name, exc)
        return False


async def render_sheet(owner: Owner, c: Character, look: Look, comfy: Comfy) -> tuple[dict[str, str], int]:
    """Render face -> front (face ref) -> back (outfit ref) and the composite. Returns (paths, seed).
    Server mode: the same chain on the server's image model (front/back as reference edits)."""
    base, seed, paths = _dir(owner), new_seed(), {}
    if settings_store.ref_images(settings_store.load()):
        for view in VIEWS:
            rel = f"characters/{c.id}_{look.id}_{view}_{seed}.png"
            ref = {"front": paths.get("face"), "back": paths.get("front")}.get(view)
            with metrics.timed("sheets", owner.id, model=server_media.image_model(), item=f"{c.id}.{look.id}.{view}",
                               seed=seed):
                await server_media.image(server_view_prompt(c, look, owner.style, view), base / rel,
                                         refs=[base / ref] if ref else None, seed=seed,
                                         size=config.SERVER_SIZES["face" if view == "face" else "body"])
            paths[view] = rel
        rel = f"characters/{c.id}_{look.id}_sheet_{seed}.png"
        if compose_sheet([base / paths[v] for v in VIEWS], base / rel):
            paths["sheet"] = rel
        return paths, seed
    for view in VIEWS:
        face = await comfy.upload(base / paths["face"], f"{owner.id}_{c.id}_{look.id}_face.png") if view == "front" else None
        body = await comfy.upload(base / paths["front"], f"{owner.id}_{c.id}_{look.id}_front.png") if view == "back" else None
        wf = workflows.sheet_view(owner.style, view_prompt(c, look, owner.style, view), seed,
                                  f"dramagen/{owner.id}/sheet_{c.id}_{look.id}", view, face, body)
        rel = f"characters/{c.id}_{look.id}_{view}_{seed}.png"
        with metrics.timed("sheets", owner.id, model=workflows.STYLES[owner.style].checkpoint,
                           item=f"{c.id}.{look.id}.{view}", seed=seed):
            files = await comfy.run(wf)
            await comfy.download(files[0], base / rel)
        paths[view] = rel
    rel = f"characters/{c.id}_{look.id}_sheet_{seed}.png"
    if compose_sheet([base / paths[v] for v in VIEWS], base / rel):
        paths["sheet"] = rel
    return paths, seed


def _store_sheet(c: Character, look_id: str, paths: dict[str, str], seed: int) -> None:
    if look_id == DEFAULT:
        c.sheet, c.sheet_seed = paths, seed
        c.portrait, c.portrait_seed = paths["face"], seed  # the face close-up is the portrait from now on
    else:
        lk = next(x for x in c.looks if x.id == look_id)
        lk.sheet, lk.sheet_seed = paths, seed


def has_sheet(owner: Owner, look: Look) -> bool:
    return bool(look.sheet.get("face")) and (_dir(owner) / look.sheet["face"]).is_file()


async def generate_sheets(owner: Owner, targets: Optional[list[tuple[str, str]]] = None, *,
                          only_missing: bool = False, comfy: Optional[Comfy] = None, llm=None,
                          progress: Progress = noop_progress) -> list[tuple[str, str]]:
    """Sheets for (character id, look id) pairs (default: every character's default look).
    Tags are filled first. Returns the pairs rendered."""
    chars = {c.id: c for c in _chars_of(owner)}
    if targets is None:
        targets = [(cid, DEFAULT) for cid in chars]
    todo = [(cid, lid) for cid, lid in targets if cid in chars
            and not (only_missing and has_sheet(owner, look_of(chars[cid], lid)))]
    if not todo:
        return []
    await progress("Tagging characters", 0.0)
    await ensure_tags(owner, llm, progress=progress)
    await llm_choice.free_local()
    comfy = comfy or Comfy()
    for i, (cid, lid) in enumerate(todo):
        c = chars[cid]
        look = look_of(c, lid)
        await progress(f"Sheet {c.name} · {look.name} ({i + 1}/{len(todo)})", 0.1 + 0.9 * i / len(todo))
        paths, seed = await render_sheet(owner, c, look, comfy)
        _store_sheet(c, look.id, paths, seed)
        _save(owner)
    await progress("Sheets ready", 1.0)
    return todo


# ---------- locations ----------

def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def match_locations(series: Series, project: Project) -> bool:
    """Link every scene to a series location by name, creating new ones. Returns True if anything changed."""
    if not project.story:
        return False
    by_name = {norm(loc.name): loc for loc in series.locations}
    changed = False
    for sc in project.story.scenes:
        loc = by_name.get(norm(sc.location))
        if not loc:
            n = 1 + max((int(x.id[1:]) for x in series.locations if x.id[1:].isdigit()), default=0)
            loc = Location(id=f"l{n}", name=sc.location, description=sc.location)
            series.locations.append(loc)
            by_name[norm(loc.name)] = loc
            changed = True
        if sc.location_id != loc.id:
            sc.location_id, changed = loc.id, True
    return changed


def plate_prompt(loc: Location, style: str) -> str:
    tags = loc.tags or _split(loc.description or loc.name, 10)
    if style == "anime":
        return f"no humans, scenery, wide shot, establishing shot, {tags}, empty room, detailed background"
    return f"empty location, wide establishing shot, nobody, {tags}, natural light, architectural photography"


async def generate_plates(series: Series, loc_ids: Optional[list[str]] = None, *, only_missing: bool = False,
                          comfy: Optional[Comfy] = None, llm=None, progress: Progress = noop_progress) -> list[str]:
    sdir = storage.series_dir(series.id)
    todo = [loc for loc in series.locations if (loc_ids is None or loc.id in loc_ids)
            and not (only_missing and loc.plate and (sdir / loc.plate).is_file())]
    if not todo:
        return []
    await ensure_tags(series, llm, progress=progress)
    await llm_choice.free_local()
    comfy = comfy or Comfy()
    server = settings_store.ref_images(settings_store.load())
    for i, loc in enumerate(todo):
        await progress(f"Location {loc.name} ({i + 1}/{len(todo)})", 0.1 + 0.9 * i / len(todo))
        seed = new_seed()
        rel = f"locations/{loc.id}_{seed}.png"
        if server:
            with metrics.timed("plates", series.id, model=server_media.image_model(), item=loc.id, seed=seed):
                await server_media.image(server_plate_prompt(loc, series.style), sdir / rel, seed=seed,
                                         size=config.SERVER_SIZES["plate"])
        else:
            wf = workflows.keyframe(series.style, plate_prompt(loc, series.style), seed,
                                    f"dramagen/{series.id}/plate_{loc.id}", [])
            with metrics.timed("plates", series.id, model=workflows.STYLES[series.style].checkpoint, item=loc.id,
                               seed=seed):
                files = await comfy.run(wf)
                await comfy.download(files[0], sdir / rel)
        loc.plate, loc.plate_seed = rel, seed
        storage.save_series(series)
    await progress("Locations ready", 1.0)
    return [loc.id for loc in todo]


# ---------- series -> episode ----------

def copy_files(series: Series, project: Project, rels) -> None:
    """Copy series files (sheets, plates) into the episode folder under the same relative paths."""
    sdir, pdir = storage.series_dir(series.id), storage.project_dir(project.id)
    for rel in rels:
        src, dest = sdir / rel, pdir / rel
        if src.is_file() and not dest.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)


def own_face(series_c: Character, c: Character, project: Project) -> bool:
    """The episode has its own look for this character (an episode sheet, or an older portrait override).
    A sheet copied from the series is not its own: those files also exist at series level, so a newer series
    sheet replaces it."""
    if c.sheet:
        sdir = storage.series_dir(project.series_id) if project.series_id else None
        return not (sdir and all((sdir / rel).is_file() for rel in c.sheet.values()))
    return bool(c.portrait and c.portrait != series_c.portrait
                and (storage.project_dir(project.id) / c.portrait).is_file())


def sync_refs(series: Series, project: Project) -> None:
    """Episode characters take the series tags, looks and sheets (the episode's own looks are kept)."""
    by_id = {c.id: c for c in series.characters}
    for c in project.story.characters if project.story else []:
        sc = by_id.get(c.id)
        if not sc:
            continue
        c.body_tags, c.outfit_tags = c.body_tags or sc.body_tags, c.outfit_tags or sc.outfit_tags
        if sc.sheet and not own_face(sc, c, project):
            c.sheet, c.sheet_seed = dict(sc.sheet), sc.sheet_seed
            c.portrait, c.portrait_seed = sc.portrait, sc.portrait_seed
        mine = {lk.id: lk for lk in c.looks}
        c.looks = [mine[lk.id] if lk.id in mine and mine[lk.id].sheet else lk.model_copy(deep=True)
                   for lk in sc.looks] + [lk for lk in c.looks if lk.id not in {x.id for x in sc.looks}]
        copy_files(series, project, [*c.sheet.values(), *(p for lk in c.looks for p in lk.sheet.values())])


async def ensure_episode_refs(project: Project, shot_ids: Optional[list[str]] = None, *,
                              comfy: Optional[Comfy] = None, progress: Progress = noop_progress) -> None:
    """Before keyframes: the looks used by these shots have sheets (rendered at series level when
    missing), scenes are linked to series locations, and everything is copied into the episode."""
    if not project.series_id or not project.story:
        return
    series = storage.load_series(project.series_id)
    changed = match_locations(series, project)
    wanted = set()
    for sc in project.story.scenes:
        for sh in sc.shots:
            if shot_ids is None or sh.id in shot_ids:
                wanted |= {(cid, sc.looks.get(cid, DEFAULT)) for cid in sh.characters}
    by_id = {c.id: c for c in series.characters}
    ep = {c.id: c for c in project.story.characters}
    wanted = sorted((cid, lid) for cid, lid in wanted if cid in by_id
                    and not (lid == DEFAULT and cid in ep and own_face(by_id[cid], ep[cid], project)))
    rendered = await generate_sheets(series, wanted, only_missing=True, comfy=comfy, progress=progress)
    if changed or rendered or any(not loc.tags for loc in series.locations):
        await ensure_tags(series, progress=progress)
        storage.save_series(series)
    sync_refs(series, project)
    storage.save(project)
