"""Append-only run log (data/metrics.jsonl) feeding the Analytics page.

Two record types:
  job   one per finished job: kind, status, queue/run seconds, error
  step  one per unit of work inside a stage: model used, seconds, item (shot/character id), extras

`current_job` is set by the job worker, so stage code only passes what it knows:
    metrics.step("clips", project.id, model="ltx23", seconds=412.3, item="s04", frames=97)
"""
from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Iterator, Optional

from . import config

current_job: ContextVar[Optional[str]] = ContextVar("current_job", default=None)
_lock = threading.Lock()


def path():
    return config.DATA_DIR / "metrics.jsonl"


def record(type_: str, **fields) -> dict:
    """Append one record; never raises (analytics must not break a render)."""
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "type": type_,
           "job_id": fields.pop("job_id", None) or current_job.get(), **fields}
    try:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(rec, ensure_ascii=False, default=str)
        with _lock, p.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    return rec


def step(stage: str, project_id: str, *, model: str, seconds: float, item: Optional[str] = None, **extra) -> dict:
    return record("step", stage=stage, project_id=project_id, model=model,
                  seconds=round(seconds, 2), item=item, **extra)


@contextmanager
def timed(stage: str, project_id: str, *, model: str, item: Optional[str] = None, **extra) -> Iterator[dict]:
    """Time a block and record a step; the yielded dict can collect extra fields."""
    info: dict = dict(extra)
    t0 = time.perf_counter()
    ok = False
    try:
        yield info
        ok = True
    finally:
        step(stage, project_id, model=model, seconds=time.perf_counter() - t0, item=item, ok=ok, **info)


def read(limit: Optional[int] = None) -> list[dict]:
    """All records (oldest first), or the last `limit`. Bad lines are skipped."""
    p = path()
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out[-limit:] if limit else out
