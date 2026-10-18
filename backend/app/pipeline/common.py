from __future__ import annotations

import random
from typing import Awaitable, Callable, Iterable, Optional

from .. import storage
from ..schemas import Character, Project, Shot

Progress = Callable[[str, float], Awaitable[None]]


async def noop_progress(_msg: str, _pct: float) -> None:
    pass


def new_seed() -> int:
    return random.randint(1, 2**31 - 1)


def require_story(project: Project):
    if not project.story:
        raise ValueError("project has no script yet")
    return project.story


def all_shots(project: Project) -> list[Shot]:
    return [s for sc in require_story(project).scenes for s in sc.shots]


def pick_shots(project: Project, shot_ids: Optional[Iterable[str]]) -> list[Shot]:
    shots = all_shots(project)
    if shot_ids is None:
        return shots
    wanted = set(shot_ids)
    return [s for s in shots if s.id in wanted]


def char_map(project: Project) -> dict[str, Character]:
    return {c.id: c for c in require_story(project).characters}


def save(project: Project) -> None:
    storage.save(project)


def scaled(progress: Progress, start: float, end: float) -> Progress:
    """Map a stage's 0..1 progress into [start, end] of a larger job."""
    async def inner(msg: str, pct: float) -> None:
        await progress(msg, start + (end - start) * pct)
    return inner
