"""Series stages: bible (outline + storyline), extend, series portraits, cover,
and episode scripts written with series context.

The bible is the source of truth for recurring characters: episodes copy them (voice, look,
portrait file) so faces and voices stay the same across the season.
"""
from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from .. import config, metrics, prompts, storage, workflows
from ..comfy_client import Comfy
from ..ollama_client import Ollama, free_comfy
from ..schemas import (Character, CharacterDraft, EpisodePlan, EpisodePlanDraft, OutlineDraft, Project,
                       Series, SeriesCreate, SeriesOutlineDraft, Story)
from . import script, visuals
from .common import Progress, new_seed, noop_progress, scaled

log = logging.getLogger(__name__)

FIRST_CHUNK_MAX = 12   # storyline entries written with the bible; longer seasons continue in chunks
CHUNK = 8
RECAP_FULL = 5         # earlier episodes recapped with their synopsis (older ones: title only)
QUOTE_BEAT = re.compile(r"^\s*[\w .'-]{1,30}:\s*['\"‘“]")
EP_PREFIX = re.compile(r"^\s*(episode|ep)\.?\s*\d+\s*[:\-—–.]\s*", re.I)


class StorylineDraft(BaseModel):
    storyline: list[EpisodePlanDraft] = Field(description="the new episode entries, in order")


class EpisodeOutlineDraft(BaseModel):
    title: str
    logline: str
    synopsis: str
    hook: str = Field(description="what grabs the viewer in the first 3 seconds")
    twist: str
    cliffhanger: str
    beats: list[str] = Field(description="6-10 story beats in order, one sentence each, from hook to cliffhanger")
    new_characters: list[CharacterDraft] = Field(default_factory=list,
                                                 description="0-2 NEW minor characters; usually empty")


# ---------- helpers ----------

def _names(c) -> set[str]:
    parts = c.name.split()
    return {p.lower() for p in (parts[0], parts[-1]) if len(p) > 1} if parts else set()


def mentions(text: str, c) -> bool:
    low = text.lower()
    return any(re.search(rf"\b{re.escape(n)}\b", low) for n in _names(c))


def _id_num(cid: str) -> int:
    m = re.fullmatch(r"c(\d+)", cid)
    return int(m[1]) if m else 0


def next_char_num(chars) -> int:
    return max((_id_num(c.id) for c in chars), default=0) + 1


def char_lines(chars) -> str:
    return "\n".join(f"- {c.id}: {c.name} ({c.gender}, {c.age}, {c.role}) — {c.personality}" for c in chars)


def assign_new_voices(new: list[CharacterDraft], existing: list[Character]) -> list[Character]:
    """Voices for added characters continue each gender's rotation after the existing cast."""
    used = {"female": 0, "male": 0}
    for c in existing:
        used[c.gender] += 1
    out = []
    for c in new:
        pool = config.VOICES[c.gender]
        out.append(Character(**c.model_dump(), voice=pool[used[c.gender] % len(pool)]))
        used[c.gender] += 1
    return out


def clean_title(title: str, series_title: Optional[str]) -> str:
    """Drop '<Series>:' and 'Episode 2 -' prefixes; the UI already shows the series and 'EP n'."""
    t = title.strip()
    if series_title and t.lower().startswith(series_title.lower()) and len(t) > len(series_title):
        t = t[len(series_title):].lstrip(" :-—–|")
    return EP_PREFIX.sub("", t).strip() or title.strip()


def _draft(c: Character) -> CharacterDraft:
    return CharacterDraft(**c.model_dump(include=set(CharacterDraft.model_fields)))


# ---------- semantic checks ----------

def storyline_issues(storyline: list[EpisodePlanDraft], first: int, count: int, chars) -> list[str]:
    issues = []
    if len(storyline) != count:
        issues.append(f"`storyline` needs exactly {count} entries (episodes {first}-{first + count - 1}), "
                      f"got {len(storyline)}")
    nums = [e.number for e in storyline]
    if nums != list(range(first, first + len(storyline))):
        issues.append(f"episode numbers must run {first}, {first + 1}, ... in order, got {nums}")
    for e in storyline:
        if chars and not any(mentions(e.synopsis, c) for c in chars):
            issues.append(f"episode {e.number} synopsis names no character; say who is involved by name")
        if len(e.cliffhanger.split()) < 3:
            issues.append(f"episode {e.number} needs a real cliffhanger (a shock, reveal or threat)")
        if len(e.synopsis.split()) < 20:
            issues.append(f"episode {e.number} synopsis is too thin; write 3-4 sentences")
    return issues


def character_issues(chars: list[CharacterDraft], lo: int, hi: int) -> list[str]:
    issues = []
    if not lo <= len(chars) <= hi:
        issues.append(f"need {lo}-{hi} characters, got {len(chars)}")
    ids = [c.id for c in chars]
    if ids != [f"c{i}" for i in range(1, len(ids) + 1)]:
        issues.append(f"character ids must be c1, c2, c3 ... in order and unique, got {ids}")
    for c in chars:
        if len(c.appearance.split()) < 8:
            issues.append(f"{c.id} appearance is too short for an image prompt")
    return issues


def series_outline_issues(o: SeriesOutlineDraft, count: int) -> list[str]:
    return character_issues(o.characters, 2, 6) + storyline_issues(o.storyline, 1, count, o.characters)


def episode_outline_issues(o: EpisodeOutlineDraft, cast: list[Character], next_num: int) -> list[str]:
    issues = []
    if not 5 <= len(o.beats) <= 12:
        issues.append(f"need 6-10 beats, got {len(o.beats)}")
    seen: list[set] = []
    for i, b in enumerate(o.beats, 1):
        words = set(re.findall(r"[a-z']+", b.lower()))
        if any(len(words & w) / max(1, len(words | w)) > 0.7 for w in seen):
            issues.append(f"beat {i} repeats an earlier beat; every beat must move the story forward")
        seen.append(words)
    quoted = sum(1 for b in o.beats if QUOTE_BEAT.match(b))
    if quoted > 1:
        issues.append(f"{quoted} beats are quoted dialogue; a beat describes what happens (who does what to whom), "
                      "e.g. 'Elena slams the photos on the desk in front of Victoria'")
    text = " ".join(o.beats)
    if cast and not any(mentions(text, c) for c in cast):
        issues.append("the beats never name a recurring character; use the cast by name")
    if len(o.new_characters) > 2:
        issues.append(f"at most 2 new characters, got {len(o.new_characters)}; reuse the recurring cast")
    want = [f"c{next_num + i}" for i in range(len(o.new_characters))]
    if [c.id for c in o.new_characters] != want:
        issues.append(f"new character ids must be {want}")
    cast_names = {n for c in cast for n in _names(c)}
    for c in o.new_characters:
        if _names(c) & cast_names:
            issues.append(f"{c.name} looks like an existing cast member; reuse that character instead")
        if len(c.appearance.split()) < 8:
            issues.append(f"{c.id} appearance is too short for an image prompt")
        if not any(mentions(b, c) for b in o.beats):
            issues.append(f"new character {c.name} never appears in the beats; give them a beat or remove them")
    if len(o.cliffhanger.split()) < 3:
        issues.append("the episode needs a real cliffhanger")
    return issues


# ---------- bible ----------

def _renumber(storyline: list[EpisodePlanDraft], first: int) -> list[EpisodePlan]:
    return [EpisodePlan(**{**e.model_dump(), "number": first + i}) for i, e in enumerate(storyline)]


def _storyline_context(series: Series) -> str:
    recent = series.storyline[-6:]
    lines = [f"EP {e.number}: {e.title}" for e in series.storyline[:-6]]
    lines += [f"EP {e.number}: {e.title} — {e.synopsis} Cliffhanger: {e.cliffhanger}" for e in recent]
    return "\n".join(lines) or "(none yet)"


async def _write_chunk(series: Series, count: int, llm, progress: Progress, pct: float,
                       season_end: Optional[int] = None) -> list[EpisodePlan]:
    first = len(series.storyline) + 1
    last = first + count - 1
    ending = ""
    if season_end is not None and last >= season_end:
        ending = (f"\n- Episode {season_end} is the season finale: pay off the central conflict "
                  "and end on a final cliffhanger.")
    prompt = prompts.load(
        "series_extend", title=series.title or "", logline=series.logline, genre=series.genre,
        synopsis=series.synopsis, episode_seconds=series.episode_seconds,
        characters=char_lines(series.characters), storyline=_storyline_context(series),
        last_cliffhanger=series.storyline[-1].cliffhanger if series.storyline else "(start of the series)",
        count=count, first=first, last=last, ending_note=ending)
    d = await script.ask_timed(
        "series_outline", series.id, f"storyline {first}-{last}", llm, prompt, StorylineDraft,
        lambda s: storyline_issues(s.storyline, first, count, series.characters),
        f"episodes {first}-{last}", progress, pct)
    return _renumber(d.storyline[:count], first)


async def _fill_storyline(series: Series, target: int, llm, progress: Progress, start: float, end: float,
                          season_end: Optional[int] = None) -> None:
    """Append chunks until the storyline has `target` entries (stops if the LLM returns nothing)."""
    while len(series.storyline) < target:
        done = len(series.storyline)
        count = min(CHUNK, target - done)
        pct = start + (end - start) * done / max(1, target)
        added = await _write_chunk(series, count, llm, progress, pct, season_end)
        if not added:
            log.warning("storyline chunk returned nothing; stopping at %d episodes", done)
            break
        series.storyline += added
        storage.save_series(series)


async def generate_outline(series: Series, llm=None, progress: Progress = noop_progress) -> Series:
    """Write the bible: title, logline, synopsis, cast and the storyline (in chunks for long seasons)."""
    llm = llm or script.script_llm()
    if isinstance(llm, Ollama):
        await free_comfy()
    n = series.episode_count
    first = n if n <= FIRST_CHUNK_MAX else CHUNK
    note = ("" if first == n else
            f" These are the first {first} of {n} episodes; the rest are written later, so pace the "
            "arc for the full season.")
    prompt = prompts.load("series_outline", premise=series.premise, genre=series.genre, style=series.style,
                          episode_count=n, episode_seconds=series.episode_seconds,
                          count=first, first=1, last=first, chunk_note=note)
    d = await script.ask_timed("series_outline", series.id, "bible", llm, prompt, SeriesOutlineDraft,
                               lambda o: series_outline_issues(o, first), "series bible", progress, 0.05)
    chars = d.characters
    if [c.id for c in chars] != [f"c{i}" for i in range(1, len(chars) + 1)]:  # lenient repair
        chars = [c.model_copy(update={"id": f"c{i}"}) for i, c in enumerate(chars, 1)]
    series.title, series.logline, series.synopsis = d.title, d.logline, d.synopsis
    series.characters = script.assign_voices(chars)
    series.storyline = _renumber(d.storyline[:n], 1)
    storage.save_series(series)
    await _fill_storyline(series, n, llm, progress, 0.4, 0.95, season_end=n)
    series.episode_count = len(series.storyline) or n
    storage.save_series(series)
    await progress(f"Series bible ready: {len(series.characters)} characters, {len(series.storyline)} episodes", 1.0)
    return series


async def extend(series: Series, count: int, llm=None, progress: Progress = noop_progress) -> Series:
    """Add `count` storyline entries continuing the arc; bumps episode_count."""
    if not series.title:
        raise ValueError("write the series outline first")
    llm = llm or script.script_llm()
    if isinstance(llm, Ollama):
        await free_comfy()
    target = len(series.storyline) + count
    await _fill_storyline(series, target, llm, progress, 0.0, 0.95)
    series.episode_count = max(series.episode_count, len(series.storyline))
    storage.save_series(series)
    await progress(f"Storyline now has {len(series.storyline)} episodes", 1.0)
    return series


# ---------- series images ----------

def _checkpoint(style: str) -> str:
    return workflows.STYLES[style].checkpoint


async def generate_portraits(series: Series, char_ids: Optional[list[str]] = None, *,
                             comfy: Optional[Comfy] = None, progress: Progress = noop_progress,
                             only_missing: bool = False) -> list[str]:
    """Series-level portraits -> <series>/characters/<cid>_<seed>.png. Returns the ids rendered."""
    comfy = comfy or Comfy()
    sdir = storage.series_dir(series.id)
    targets = [c for c in series.characters
               if (char_ids is None or c.id in char_ids)
               and not (only_missing and c.portrait and (sdir / c.portrait).is_file())]
    if not targets:
        return []
    await Ollama().unload()  # free the script model's VRAM for SDXL
    for i, c in enumerate(targets):
        await progress(f"Portrait {c.name} ({i + 1}/{len(targets)})", i / len(targets))
        seed = new_seed()
        wf = workflows.portrait(series.style, visuals.portrait_prompt(c, series.style), seed,
                                f"dramagen/{series.id}/portrait_{c.id}")
        with metrics.timed("portraits", series.id, model=_checkpoint(series.style), item=c.id, seed=seed):
            files = await comfy.run(wf)
            rel = f"characters/{c.id}_{seed}.png"
            await comfy.download(files[0], sdir / rel)
        c.portrait, c.portrait_seed = rel, seed
        storage.save_series(series)
    await progress("Portraits ready", 1.0)
    return [c.id for c in targets]


def cover_prompt(series: Series, leads: list[Character]) -> str:
    style = series.style
    logline = visuals._replace_names(series.logline, series.characters) if series.logline else ""
    parts = []
    if style == "anime":
        girls = sum(c.gender == "female" for c in leads)
        boys = len(leads) - girls
        tags = ([f"{girls}girl{'s' if girls > 1 else ''}"] if girls else []) + \
               ([f"{boys}boy{'s' if boys > 1 else ''}"] if boys else [])
        parts.append(", ".join(tags) or "scenery")
    parts.append(f"dramatic key art poster for a {series.genre} drama series, vertical poster composition")
    if logline:
        parts.append(logline)
    for i, c in enumerate(leads):
        where = "" if len(leads) == 1 else (" on the left" if i == 0 else " on the right")
        parts.append(f"the {visuals.age_noun(c)}{where}: {c.appearance}, wearing {c.wardrobe}, intense expression")
    parts.append("moody cinematic lighting, rich colour grading, strong silhouette, empty space at the top of the frame")
    return ". ".join(p.strip().rstrip(".") for p in parts if p)


async def generate_cover(series: Series, prompt: Optional[str] = None, use_characters: bool = True, *,
                         comfy: Optional[Comfy] = None, progress: Progress = noop_progress) -> str:
    """Poster key art -> covers/<seed>.png (no text; the UI overlays the title)."""
    comfy = comfy or Comfy()
    sdir = storage.series_dir(series.id)
    leads = series.characters[:2]
    refs: list[str] = []
    if use_characters and leads:
        await generate_portraits(series, [c.id for c in leads], comfy=comfy, only_missing=True,
                                 progress=scaled(progress, 0, 0.4))
        refs = [await comfy.upload(sdir / c.portrait, f"{series.id}_{c.id}.png")
                for c in leads if c.portrait and (sdir / c.portrait).is_file()]
    await Ollama().unload()
    text = (prompt or "").strip() or cover_prompt(series, leads)
    seed = new_seed()
    await progress("Painting the cover", 0.5)
    wf = workflows.cover(series.style, text, seed, f"dramagen/{series.id}/cover", refs)
    with metrics.timed("cover", series.id, model=_checkpoint(series.style), item="cover", seed=seed, refs=len(refs)):
        files = await comfy.run(wf)
        rel = f"covers/{seed}.png"
        await comfy.download(files[0], sdir / rel)
    series.cover, series.cover_seed, series.cover_prompt = rel, seed, text
    storage.save_series(series)
    await progress("Cover ready", 1.0)
    return rel


# ---------- episodes ----------

def plan_for(series: Series, number: Optional[int]) -> Optional[EpisodePlan]:
    return next((e for e in series.storyline if e.number == number), None)


def cast_for(series: Series, number: int) -> list[Character]:
    """Characters known by episode `number` (bible + those introduced in earlier episodes or this one)."""
    return [c for c in series.characters if c.introduced_in is None or c.introduced_in <= number]


def copy_portrait(series: Series, c: Character, project: Project) -> bool:
    """Copy a series portrait into the episode folder (same relative path). False if there is none."""
    if not c.portrait:
        return False
    src = storage.series_dir(series.id) / c.portrait
    if not src.is_file():
        return False
    dest = storage.project_dir(project.id) / c.portrait
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    return True


def episode_character(series: Series, sc: Character, project: Project) -> Character:
    """The series character as the episode should hold it (portrait copied in when available)."""
    c = sc.model_copy(deep=True)
    if not copy_portrait(series, sc, project):
        c.portrait, c.portrait_seed = None, None
    return c


def _recap(series: Series, number: int) -> tuple[str, str]:
    """('previously on' text, how the previous episode ended)."""
    eps = {p.episode_number: p for p in storage.list_episodes(series.id)}
    earlier = [e for e in series.storyline if e.number < number]
    lines, last_cliff = [], ""
    for i, e in enumerate(earlier):
        p = eps.get(e.number)
        story = p.story if p else None
        title = story.title if story else e.title
        if i < len(earlier) - RECAP_FULL:
            lines.append(f"EP {e.number}: {title}")
            continue
        synopsis = story.synopsis if story else e.synopsis
        lines.append(f"EP {e.number}: {title} — {synopsis}")
        last_cliff = story.cliffhanger if story else e.cliffhanger
    return "\n".join(lines), last_cliff


def _prune_stale(series: Series, project: Project) -> None:
    """Re-running an episode script: drop characters this episode added before, unless they have
    a portrait or another episode uses them."""
    n = project.episode_number
    used = {c.id for p in storage.list_episodes(series.id) if p.id != project.id and p.story
            for c in p.story.characters}
    series.characters = [c for c in series.characters
                         if not (c.introduced_in == n and not c.portrait and c.id not in used)]


async def generate_episode_script(project: Project, llm=None, progress: Progress = noop_progress) -> Story:
    """Episode outline with series context, then the regular shot-list call."""
    series = storage.load_series(project.series_id)
    n = project.episode_number or 1
    llm = llm or script.script_llm()
    if isinstance(llm, Ollama):
        await free_comfy()
    _prune_stale(series, project)
    cast = cast_for(series, n)
    next_num = next_char_num(series.characters)
    plan = plan_for(series, n)
    nxt = plan_for(series, n + 1)
    recap, last_cliff = _recap(series, n)
    prompt = prompts.load(
        "episode_outline", number=n, series_title=series.title or "Untitled", logline=series.logline,
        series_synopsis=series.synopsis, genre=project.genre, style=project.style,
        target_seconds=project.target_seconds,
        characters="\n".join(f"- {c.id}: {c.name} ({c.gender}, {c.age}, {c.role}) — {c.personality}"
                             for c in cast) or "(none yet)",
        recap=recap or "(this is the first episode)",
        plan_title=plan.title if plan else f"Episode {n}",
        plan_synopsis=plan.synopsis if plan else project.premise,
        plan_cliffhanger=plan.cliffhanger if plan else "(your choice)",
        next_episode=(f"NEXT EPISODE ({n + 1}, for setup only; its events must NOT happen in this episode) — "
                      f"{nxt.title}: {nxt.synopsis}\n"
                      "This episode stops right before that, and its cliffhanger leads straight into it.") if nxt else
                     "This is the last planned episode: pay off the arc and end on a final cliffhanger.",
        pickup_note=(f" Open on the immediate aftermath of how episode {n - 1} ended (\"{last_cliff}\"); "
                     "show what happens next, don't repeat it word for word.") if last_cliff else
                    " Open on conflict or a shock, no slow intro.",
        next_ids=", ".join(f"c{next_num + i}" for i in range(2)))
    eo = await script.ask_timed("script", project.id, "outline", llm, prompt, EpisodeOutlineDraft,
                                lambda o: episode_outline_issues(o, cast, next_num),
                                "episode outline", progress, 0.1)

    eo.title = clean_title(eo.title, series.title)

    # new characters: lenient repair (cap 2, ids after the series' last id, drop name clashes)
    cast_names = {nm for c in cast for nm in _names(c)}
    new_drafts = [c for c in eo.new_characters if not (_names(c) & cast_names)][:2]
    new_drafts = [c.model_copy(update={"id": f"c{next_num + i}"}) for i, c in enumerate(new_drafts)]
    new_chars = assign_new_voices(new_drafts, series.characters)
    for c in new_chars:
        c.introduced_in = n

    # shot list sees the cast this episode actually uses (all of it if nothing matches)
    ep_text = " ".join([eo.synopsis, eo.hook, eo.twist, eo.cliffhanger, *eo.beats])
    involved = [c for c in cast if mentions(ep_text, c)] or cast
    pool = involved + new_chars
    outline = OutlineDraft(**eo.model_dump(exclude={"new_characters"}), characters=[_draft(c) for c in pool])
    shotlist = await script.generate_shotlist(project, outline, llm, progress)
    story = script.build_story(outline, shotlist)

    # keep series voices/portraits: swap in the stored characters, only those on screen or named
    on_screen = {cid for sc in story.scenes for s in sc.shots
                 for cid in [*s.characters, *(ln.character_id for ln in s.dialogue)]}
    involved_ids, new_ids = {c.id for c in involved}, {c.id for c in new_chars}
    used = [c for c in pool if c.id in on_screen or c.id in involved_ids]
    story.characters = [c.model_copy() if c.id in new_ids else episode_character(series, c, project)
                        for c in used]
    story = script.fit_to_target(story, project.target_seconds)

    # append the new characters to the bible (reload: the series may have changed meanwhile)
    fresh = storage.load_series(series.id)
    fresh.characters = [c for c in fresh.characters
                        if c.id in {x.id for x in series.characters} or c.introduced_in != n]
    known = {c.id for c in fresh.characters}
    fresh.characters += [c for c in new_chars if c in used and c.id not in known]
    storage.save_series(fresh)
    await progress(f"Script ready: {sum(len(s.shots) for s in story.scenes)} shots, ~{story.duration_s}s", 1.0)
    return story


async def ensure_episode_portraits(project: Project, shot_ids: Optional[list[str]] = None, *,
                                   comfy: Optional[Comfy] = None, progress: Progress = noop_progress) -> None:
    """Before keyframes: characters in these shots that lack an episode portrait get the series one
    (rendered at series level first if missing). Episode overrides are kept."""
    if not project.series_id or not project.story:
        return
    series = storage.load_series(project.series_id)
    by_id = {c.id: c for c in series.characters}
    shots = [s for sc in project.story.scenes for s in sc.shots if shot_ids is None or s.id in shot_ids]
    needed = {cid for s in shots for cid in s.characters}
    pdir = storage.project_dir(project.id)
    lacking = [c for c in project.story.characters
               if c.id in needed and c.id in by_id and not (c.portrait and (pdir / c.portrait).is_file())]
    if not lacking:
        return
    missing = [c.id for c in lacking if not (by_id[c.id].portrait and
                                             (storage.series_dir(series.id) / by_id[c.id].portrait).is_file())]
    if missing:
        await generate_portraits(series, missing, comfy=comfy, only_missing=True, progress=progress)
    for c in lacking:
        sc = by_id[c.id]
        if copy_portrait(series, sc, project):
            c.portrait, c.portrait_seed = sc.portrait, sc.portrait_seed
    storage.save(project)


def sync_characters(project: Project) -> Project:
    """Copy series characters (look, voice, portrait) into the episode story; shots stay as they are.
    Series characters missing from the episode are added; episode-only characters are kept."""
    if not project.series_id:
        raise ValueError("not an episode")
    if not project.story:
        raise ValueError("generate the script first")
    series = storage.load_series(project.series_id)
    current = {c.id: i for i, c in enumerate(project.story.characters)}
    for sc in cast_for(series, project.episode_number or 1):
        ec = episode_character(series, sc, project)
        if sc.id in current:
            old = project.story.characters[current[sc.id]]
            if not ec.portrait:  # series has no portrait yet: keep the episode's
                ec.portrait, ec.portrait_seed = old.portrait, old.portrait_seed
            project.story.characters[current[sc.id]] = ec
        else:
            project.story.characters.append(ec)
    return storage.save(project)


# ---------- standalone → series ----------

CONVERT_SKIP = {"render", ".trash"}  # temp files are not worth copying


def convert_to_series(project: Project, episode_count: int = 1) -> tuple[Series, Project]:
    """Copy a standalone drama into a new series as EP 1. The original folder is left untouched.

    The bible comes from the story (title, logline, synopsis, characters with portraits copied to the
    series); the storyline gets EP 1 from the story. Paths in project.json are relative, so the copied
    episode folder stays valid as is.
    """
    if project.series_id:
        raise ValueError("already an episode of a series")
    if not project.story:
        raise ValueError("generate the script first")
    story = project.story
    series = storage.create_series(SeriesCreate(
        premise=project.premise, genre=project.genre, style=project.style,
        episode_count=max(1, episode_count), episode_seconds=project.target_seconds,
        video_mode=project.video_mode))
    src = storage.project_dir(project.id)
    ep_id = storage.episode_id(series.id, 1)
    dest = storage.project_dir(ep_id)
    shutil.copytree(src, dest, ignore=lambda d, names: [n for n in names if Path(d) == src and n in CONVERT_SKIP]
                    + [n for n in names if n.endswith(".tmp")])

    sdir = storage.series_dir(series.id)
    chars = []
    for c in story.characters:
        sc = c.model_copy(deep=True)
        sc.introduced_in = None
        if c.portrait and (src / c.portrait).is_file():
            (sdir / c.portrait).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / c.portrait, sdir / c.portrait)
        else:
            sc.portrait = sc.portrait_seed = None
        chars.append(sc)
    series.title, series.logline, series.synopsis = story.title, story.logline, story.synopsis
    series.characters = chars
    series.storyline = [EpisodePlan(number=1, title=story.title, synopsis=story.synopsis,
                                    cliffhanger=story.cliffhanger)]
    storage.save_series(series)

    ep = project.model_copy(deep=True)
    ep.id, ep.series_id, ep.episode_number = ep_id, series.id, 1
    if not ep.publish.title:
        ep.publish.title = f"{story.title} — EP 1"
    storage.save(ep)
    return series, ep
