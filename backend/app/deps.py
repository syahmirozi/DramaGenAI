"""Helpers shared by main.py and the routers."""
from fastapi import HTTPException

from . import storage
from .jobs import manager as jobs
from .schemas import Project, Series


def load_project(project_id: str) -> Project:
    try:
        return storage.load(project_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "project not found")


def load_series(series_id: str) -> Series:
    try:
        return storage.load_series(series_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "series not found")


def ensure_idle(owner_id: str) -> None:
    """409 while a job for this project/series id is queued or running."""
    if active := jobs.active_for(owner_id):
        raise HTTPException(409, f"busy with job {active.id} ({active.kind})")
