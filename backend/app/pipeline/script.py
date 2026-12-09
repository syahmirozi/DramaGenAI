"""Stage 1: premise -> outline -> shot list -> Story, via the script LLM (Ollama, OpenAI or a server).

Two LLM calls instead of one keeps a 14B model on track. Each call is schema-constrained,
then checked for semantic problems (unknown character ids, wrong shot count); problems are
fed back to the model for another attempt, and anything left after the last attempt is
repaired leniently so the user always gets an editable script.
"""
from __future__ import annotations

import logging
import time
from typing import Awaitable, Callable, Optional, TypeVar

from pydantic import BaseModel

from .. import config, llm as llm_choice, metrics, prompts
from . import formats
from ..claude_client import ClaudeCli
from ..ollama_client import LLMError, Ollama, free_comfy
from ..openai_client import OpenAIChat
from ..schemas import (Character, Line, OutlineDraft, Project, Scene, Shot,
                       ShotListDraft, Story)

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
Progress = Callable[[str, float], Awaitable[None]]

MAX_ATTEMPTS = 3


async def _noop(_msg: str, _pct: float) -> None:
    pass


def target_shot_count(target_seconds: int, narrated: bool = False) -> int:
    """Narrated formats get fewer, longer shots (one narration line each)."""
    return max(4, round(target_seconds / (5.5 if narrated else 3.5)))


def word_budget(target_seconds: int) -> int:
    """Spoken words that fit the target length (pauses between lines take the rest)."""
    return round(target_seconds * config.WORDS_PER_SECOND * 0.85)


# ---------- semantic checks ----------

def outline_issues(o: OutlineDraft, fmt: str = "drama") -> list[str]:
    issues = []
    lo, hi = formats.spec(fmt).chars
    if not lo <= len(o.characters) <= hi:
        issues.append(f"need {lo}-{hi} characters, got {len(o.characters)}")
    ids = [c.id for c in o.characters]
    if len(set(ids)) != len(ids):
        issues.append(f"character ids must be unique, got {ids}")
    if not 5 <= len(o.beats) <= 12:
        issues.append(f"need 6-10 beats, got {len(o.beats)}")
    for c in o.characters:
        if not any(c.name.split()[-1].lower() in b.lower() or c.name.split()[0].lower() in b.lower()
                   for b in o.beats):
            issues.append(f"character {c.name} never appears in the beats; give them a beat or remove them")
        if len(c.appearance.split()) < 8:
            issues.append(f"{c.id} appearance is too short for an image prompt")
    return issues


def shotlist_issues(s: ShotListDraft, char_ids: set[str], want_shots: int, fmt: str = "drama",
                    product: str = "", target_s: int = 0) -> list[str]:
    """`product`: an ad's product name (a visual that names it shows it). `target_s`: narrated formats
    check the spoken words against the length."""
    issues = []
    spec = formats.spec(fmt)
    shots = [sh for sc in s.scenes for sh in sc.shots]
    lo, hi = int(want_shots * 0.7), int(want_shots * 1.4) + 1
    if not lo <= len(shots) <= hi:
        issues.append(f"need about {want_shots} shots ({lo}-{hi}), got {len(shots)}")
    lo_sc, hi_sc = (1, 5) if fmt != "drama" else (2, 4)
    if not lo_sc <= len(s.scenes) <= hi_sc:
        issues.append(f"need {lo_sc}-{hi_sc} scenes in different locations or moments, got {len(s.scenes)}")
    static = sum(1 for sh in shots if len(sh.motion.split()) < 5)
    if static > len(shots) // 4:
        issues.append(f"{static} shots have a vague `motion`; every motion needs a subject action "
                      "AND a camera move, e.g. 'she slams the tray down, slow push-in on her face'")
    thin = [i for i, sh in enumerate(shots, 1) if len(sh.visual.split()) < 12]
    if len(thin) > len(shots) // 4:
        issues.append(f"shots {thin} have a thin `visual`; describe pose, expression, setting and lighting "
                      "in at least 15 words")
    for i, sh in enumerate(shots, 1):
        bad = [c for c in sh.characters if c not in char_ids]
        if bad:
            issues.append(f"shot {i}: unknown character ids {bad}")
        for ln in sh.dialogue:
            if ln.character_id != "narrator" and ln.character_id not in char_ids:
                issues.append(f"shot {i}: unknown speaker {ln.character_id!r}")
            if len(ln.text.split()) > spec.line_words:
                issues.append(f"shot {i}: line too long ({len(ln.text.split())} words), keep under "
                              f"{spec.line_words if spec.narrated else 15}")
    if sum(len(sh.dialogue) for sh in shots) == 0:
        issues.append("there is no dialogue at all")
    elif spec.narrated and sum(1 for sh in shots if sh.dialogue) < len(shots) * 0.6:
        issues.append("the narration carries this format: give almost every shot one narration line")
    words = sum(len(ln.text.split()) for sh in shots for ln in sh.dialogue)
    if spec.narrated and target_s and words > word_budget(target_s) * 1.25:
        issues.append(f"the spoken text is {words} words but {target_s} seconds fit about {word_budget(target_s)}: "
                      "shorten the lines (or drop a shot) so the video keeps its length")
    shows = sum(1 for sh in shots if sh.product or (product and product.lower() in sh.visual.lower()))
    if fmt == "ad" and shots and shows < len(shots) / 3:
        issues.append("show the product: set `product` true on the shots where it is visible (at least a third)")
    return issues


# ---------- LLM call with feedback retries ----------

async def _ask(llm: Ollama, user_prompt: str, schema: type[T], check: Callable[[T], list[str]],
               label: str, progress: Progress, pct: float, stats: Optional[dict] = None,
               system: Optional[str] = None) -> T:
    """`stats` (optional) receives attempts and remaining issues, for metrics. `system`: the format's
    writer brief (default: the drama one)."""
    stats = stats if stats is not None else {}
    messages = [{"role": "system", "content": system or prompts.load("system")},
                {"role": "user", "content": user_prompt}]
    best: Optional[T] = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        stats["attempts"] = attempt
        await progress(f"Writing {label} (attempt {attempt})", pct)
        try:
            result, raw = await llm.chat_json(messages, schema)
        except LLMError as exc:
            log.warning("%s attempt %d invalid JSON: %s", label, attempt, exc)
            messages.append({"role": "user", "content": f"That was not valid JSON for the schema: {exc}. Try again."})
            continue
        issues = check(result)
        stats["issues"] = len(issues)
        best = result
        if not issues:
            return result
        log.warning("%s attempt %d issues: %s", label, attempt, issues)
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": "Fix these problems and return the full JSON again:\n- "
                                                 + "\n- ".join(issues)}]
    if best is None:
        raise LLMError(f"could not get a valid {label} after {MAX_ATTEMPTS} attempts")
    return best


# ---------- assembly ----------

def assign_voices(chars) -> list[Character]:
    used = {"female": 0, "male": 0}
    out = []
    for c in chars:
        pool = config.VOICES[c.gender]
        out.append(Character(**c.model_dump(), voice=pool[used[c.gender] % len(pool)]))
        used[c.gender] += 1
    return out


def estimate_duration(shot_type: str, lines: list[Line]) -> float:
    words = sum(len(ln.text.split()) for ln in lines)
    speech = words / config.WORDS_PER_SECOND + 0.4 * len(lines)
    base = 3.0 if shot_type in ("wide shot", "insert") else 2.5
    d = max(base, speech + 0.5)
    # Long speech beyond the max is kept: the clip gets held/extended at assembly.
    d = max(config.SHOT_MIN_S, min(d, config.SHOT_MAX_S)) if speech + 0.5 <= config.SHOT_MAX_S else speech + 0.5
    return round(d, 1)


def visible_characters(listed: list[str], visual: str, chars: list[Character]) -> list[str]:
    """Listed ids plus anyone named in the visual text (the LLM often forgets to list them)."""
    ids = [c for c in listed if any(ch.id == c for ch in chars)]
    low = visual.lower()
    ids += [ch.id for ch in chars if ch.name.lower() in low]
    return list(dict.fromkeys(ids))


def build_story(outline: OutlineDraft, shotlist: ShotListDraft, product: str = "") -> Story:
    """`product`: an ad's product name; a shot whose visual names it counts as showing it."""
    chars = assign_voices(outline.characters)
    char_ids = {c.id for c in chars}
    scenes = []
    n = 0
    for si, sc in enumerate(shotlist.scenes, 1):
        shots = []
        for sh in sc.shots:
            n += 1
            lines = [Line(character_id=ln.character_id if ln.character_id in char_ids else "narrator",
                          text=ln.text.strip(), emotion=ln.emotion)
                     for ln in sh.dialogue if ln.text.strip()]
            shots.append(Shot(
                id=f"s{n:02d}", shot_type=sh.shot_type,
                characters=visible_characters(sh.characters, sh.visual, chars),
                visual=sh.visual, motion=sh.motion, dialogue=lines,
                duration_s=estimate_duration(sh.shot_type, lines),
                product=bool(sh.product or (product and product.lower() in sh.visual.lower())),
            ))
        if shots:
            scenes.append(Scene(id=f"sc{si}", location=sc.location, time_of_day=sc.time_of_day,
                                mood=sc.mood, shots=shots))
    return Story(**outline.model_dump(exclude={"characters"}), characters=chars, scenes=scenes)


def fit_to_target(story: Story, target_seconds: float) -> Story:
    """Stretch shots (up to SHOT_MAX_S) when the cut runs short; dialogue timing only ever grows."""
    shots = [s for sc in story.scenes for s in sc.shots]
    for _ in range(3):
        total = sum(s.duration_s for s in shots)
        if total >= target_seconds * 0.95:
            break
        room = [s for s in shots if s.duration_s < config.SHOT_MAX_S]
        if not room:
            break
        extra = (target_seconds - total) / len(room)
        for s in room:
            s.duration_s = round(min(config.SHOT_MAX_S, s.duration_s + extra), 1)
    return story


# ---------- entry points ----------

def llm_name(llm) -> str:
    """'<provider>:<model>' for metrics (provider = ollama, claude, openai or the inference server's name)."""
    prov = "ollama"
    if isinstance(llm, ClaudeCli):
        prov = "claude"
    elif isinstance(llm, OpenAIChat):
        prov = "openai" if llm.name == "OpenAI" else llm.name
    return f"{prov}:{getattr(llm, 'model', 'unknown')}"


async def ask_timed(stage: str, owner_id: str, item: str, llm, user_prompt: str, schema: type[T],
                    check: Callable[[T], list[str]], label: str, progress: Progress, pct: float,
                    system: Optional[str] = None) -> T:
    """`_ask` plus one metrics step (model, seconds, attempts)."""
    stats: dict = {}
    t0 = time.perf_counter()
    ok = False
    try:
        result = await _ask(llm, user_prompt, schema, check, label, progress, pct, stats, system)
        ok = True
        return result
    finally:
        metrics.step(stage, owner_id, model=llm_name(llm), seconds=time.perf_counter() - t0, item=item,
                     attempts=stats.get("attempts", 0), issues=stats.get("issues"), ok=ok)


async def generate_outline(project: Project, llm: Ollama, progress: Progress = _noop) -> OutlineDraft:
    prompt = prompts.load("outline", premise=project.premise, genre=project.genre,
                          style=project.style, target_seconds=project.target_seconds)
    prompt += formats.rules(project.format, formats.brief_of(project))
    return await ask_timed("script", project.id, "outline", llm, prompt, OutlineDraft,
                           lambda o: outline_issues(o, project.format), "outline", progress, 0.1,
                           system=formats.system(project.format))


async def generate_shotlist(project: Project, outline: OutlineDraft, llm: Ollama,
                            progress: Progress = _noop) -> ShotListDraft:
    narrated = formats.spec(project.format).narrated
    want = target_shot_count(project.target_seconds, narrated)
    char_lines = "\n".join(f"- {c.id}: {c.name} ({c.gender}, {c.age}, {c.role}) — {c.personality}"
                           for c in outline.characters) or "(none: nobody appears on screen; use [] and 'narrator')"
    prompt = prompts.load("shots", title=outline.title, synopsis=outline.synopsis, hook=outline.hook,
                          twist=outline.twist, cliffhanger=outline.cliffhanger, style=project.style,
                          characters=char_lines, shot_count=want, target_seconds=project.target_seconds,
                          beats="\n".join(f"{i}. {b}" for i, b in enumerate(outline.beats, 1)))
    prompt += formats.rules(project.format, formats.brief_of(project))
    if narrated:
        budget = word_budget(project.target_seconds)
        prompt += (f"\nLength: about {budget} spoken words in total for {project.target_seconds} seconds "
                   f"(about {budget // want} words per shot). Longer narration makes the video too long.\n")
    ids = {c.id for c in outline.characters}
    return await ask_timed("script", project.id, "shotlist", llm, prompt, ShotListDraft,
                           lambda s: shotlist_issues(s, ids, want, project.format, product_name(project),
                                                     project.target_seconds),
                           "shot list", progress, 0.5,
                           system=formats.system(project.format))


def product_name(project: Project) -> str:
    brief = formats.brief_of(project) if project.format == "ad" else None
    return brief.product.strip() if brief and brief.product else ""


def script_llm():
    """The LLM chosen in Settings: local Ollama (default), OpenAI, or a chat model on an inference server."""
    return llm_choice.script_llm()


async def generate_script(project: Project, llm=None, progress: Progress = _noop) -> Story:
    llm = llm or script_llm()
    if isinstance(llm, Ollama):
        await free_comfy()  # the GPU is shared; SDXL/Wan may still be resident
    outline = await generate_outline(project, llm, progress)
    shotlist = await generate_shotlist(project, outline, llm, progress)
    story = fit_to_target(build_story(outline, shotlist, product_name(project)), project.target_seconds)
    await progress(f"Script ready: {sum(len(s.shots) for s in story.scenes)} shots, ~{story.duration_s}s", 1.0)
    return story
