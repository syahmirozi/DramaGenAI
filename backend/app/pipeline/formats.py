"""What is being made: a short drama (default), an ad / promotion video, a documentary, or a narrated story
(e.g. a horror story told by one storyteller). The format changes the writer's brief (system prompt + a rules
block appended to every script prompt), the script checks, the product references (ads), the end card (ads)
and the music. Prompt texts: prompts/system_<format>.md, prompts/format_<format>.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .. import prompts, storage
from ..schemas import AdBrief, Project, Series


@dataclass(frozen=True)
class Spec:
    label: str
    noun: str                 # "drama series", "ad", … (cover prompt, music)
    chars: tuple[int, int]    # characters in one script
    series_chars: tuple[int, int]
    narrated: bool            # narration carries the video (longer lines, most shots spoken)
    line_words: int           # longest allowed line


SPECS: dict[str, Spec] = {
    "drama": Spec("Short drama", "drama series", (2, 4), (2, 6), False, 25),
    "ad": Spec("Ad / promotion", "advertisement", (0, 3), (0, 4), True, 22),
    "documentary": Spec("Documentary", "documentary", (0, 4), (0, 6), True, 25),
    "story": Spec("Narrated story", "narrated story", (1, 3), (1, 6), True, 25),
}


def spec(fmt: Optional[str]) -> Spec:
    return SPECS.get(fmt or "drama", SPECS["drama"])


def system(fmt: Optional[str]) -> str:
    return prompts.load("system" if (fmt or "drama") == "drama" else f"system_{fmt}")


def brief_of(project: Project) -> Optional[AdBrief]:
    """Episodes use the series' brief (photos are uploaded there); standalone videos their own."""
    if project.series_id:
        try:
            return storage.load_series(project.series_id).brief or project.brief
        except FileNotFoundError:
            pass
    return project.brief


def brief_text(brief: Optional[AdBrief]) -> str:
    if not brief:
        return ""
    rows = [("Product", brief.product), ("Brand", brief.brand), ("What it is / looks like", brief.description),
            ("Selling points", brief.selling_points), ("Audience", brief.audience), ("Call to action", brief.cta)]
    return "\n".join(f"- {k}: {v.strip()}" for k, v in rows if v and v.strip())


def rules(fmt: Optional[str], brief: Optional[AdBrief] = None) -> str:
    """Block appended to a script prompt ('' for dramas: their prompts are written for them)."""
    if (fmt or "drama") == "drama":
        return ""
    out = "\n\n" + prompts.load(f"format_{fmt}").strip()
    if fmt == "ad":
        out += "\n\nThe brief:\n" + (brief_text(brief) or "- (no brief given: invent a plausible product from the premise)")
    return out + "\n"


def owner_dir(project: Project) -> Path:
    """Where the brief's files live: the series folder for episodes, else the project folder."""
    return storage.series_dir(project.series_id) if project.series_id else storage.project_dir(project.id)


def product_photo(project: Project) -> Optional[Path]:
    brief = brief_of(project)
    if not brief:
        return None
    root = owner_dir(project)
    return next((root / p for p in brief.photos if (root / p).is_file()), None)


def logo(project: Project) -> Optional[Path]:
    brief = brief_of(project)
    if not brief or not brief.logo:
        return None
    path = owner_dir(project) / brief.logo
    return path if path.is_file() else None
