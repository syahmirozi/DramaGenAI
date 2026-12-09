"""Export a series (with all its episodes) or a standalone drama as one .zip, and import it on another PC.

The zip holds `manifest.json` and the item's folder as it is under projects/ (paths inside project.json /
series.json are relative, so nothing needs rewriting unless the id is taken). Rebuildable or temporary
folders (render/, .trash/, compare/) are left out. Media is stored, not compressed (it already is).

Import never overwrites: if the id exists on this PC, the item gets a new id (series id, its episodes'
ids and series_id are rewritten) and the title says it's a copy.
"""
from __future__ import annotations

import json
import re
import shutil
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Literal, Optional

from pydantic import BaseModel

from . import config, storage

FORMAT = "dramagen-export"
VERSION = 1
SKIP_DIRS = {"render", ".trash", "compare"}
STORED = {".mp4", ".webm", ".png", ".jpg", ".jpeg", ".webp", ".wav", ".flac", ".mp3", ".m4a", ".ogg", ".zip"}
Kind = Literal["series", "project"]


class ImportResult(BaseModel):
    kind: Kind
    id: str
    title: str
    renamed_from: Optional[str] = None   # the id in the zip, when it was taken here
    files: int


def _root(kind: Kind, item_id: str) -> Path:
    return storage.series_dir(item_id) if kind == "series" else storage.project_dir(item_id)


def _title(kind: Kind, item_id: str) -> str:
    if kind == "series":
        return storage.load_series(item_id).title or item_id
    p = storage.load(item_id)
    return (p.story.title if p.story else "") or p.premise[:40] or item_id


def export_name(kind: Kind, item_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", _title(kind, item_id)).strip("_")[:40] or kind
    return f"DramaGen_{slug}_{item_id}.zip"


def export(kind: Kind, item_id: str, dest: Path) -> Path:
    """Write the zip to `dest` (a .part file first, so a half-written export is never mistaken for one)."""
    root = _root(kind, item_id)
    if kind == "project" and storage.load(item_id).series_id:
        raise ValueError("episodes travel with their series: export the series")
    manifest = {"format": FORMAT, "version": VERSION, "kind": kind, "id": item_id, "title": _title(kind, item_id),
                "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(part, "w", allowZip64=True) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root)
            if not f.is_file() or SKIP_DIRS & set(rel.parts) or f.suffix == ".part":
                continue
            method = zipfile.ZIP_STORED if f.suffix.lower() in STORED else zipfile.ZIP_DEFLATED
            z.write(f, f"{item_id}/{rel.as_posix()}", compress_type=method)
    part.replace(dest)
    return dest


def _safe_members(z: zipfile.ZipFile, top: str) -> list[zipfile.ZipInfo]:
    out = []
    for info in z.infolist():
        if info.filename == "manifest.json" or info.is_dir():
            continue
        p = PurePosixPath(info.filename.replace("\\", "/"))
        if p.is_absolute() or ".." in p.parts or not p.parts or p.parts[0] != top or ":" in info.filename:
            raise ValueError(f"unsafe path in the zip: {info.filename!r}")
        out.append(info)
    return out


def import_zip(src: Path) -> ImportResult:
    with zipfile.ZipFile(src) as z:
        try:
            manifest = json.loads(z.read("manifest.json"))
        except KeyError as exc:
            raise ValueError("not a DramaGenAI export (no manifest.json)") from exc
        if manifest.get("format") != FORMAT or manifest.get("kind") not in ("series", "project"):
            raise ValueError("not a DramaGenAI export")
        if int(manifest.get("version", 0)) > VERSION:
            raise ValueError("this export comes from a newer DramaGenAI: update the app first")
        kind, old = manifest["kind"], str(manifest["id"])
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", old):
            raise ValueError("bad id in the export")
        members = _safe_members(z, old)
        taken = _root(kind, old).exists()
        new = uuid.uuid4().hex[:10] if taken else old
        tmp = config.PROJECTS_DIR / f".import_{uuid.uuid4().hex[:8]}"
        try:
            for info in members:
                rel = PurePosixPath(info.filename.replace("\\", "/")).relative_to(old)
                out = tmp.joinpath(*rel.parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as fin, open(out, "wb") as fout:
                    shutil.copyfileobj(fin, fout, 1 << 20)
            if new != old:
                _rename(kind, tmp, old, new)
            tmp.replace(_root(kind, new))
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
    return ImportResult(kind=kind, id=new, title=_title(kind, new), renamed_from=old if new != old else None,
                        files=len(members))


def _rename(kind: Kind, folder: Path, old: str, new: str) -> None:
    """Give an imported item a free id: the series (and each episode's id + series_id), or the drama."""
    if kind == "series":
        sj = folder / "series.json"
        d = json.loads(sj.read_text(encoding="utf-8"))
        d["id"], d["title"] = new, f"{d.get('title') or 'Series'} (imported copy)"
        sj.write_text(json.dumps(d, indent=2), encoding="utf-8")
        for pj in (folder / "episodes").glob("*/project.json"):
            p = json.loads(pj.read_text(encoding="utf-8"))
            p["series_id"] = new
            if p.get("episode_number") is not None:
                p["id"] = storage.episode_id(new, int(p["episode_number"]))
            pj.write_text(json.dumps(p, indent=2), encoding="utf-8")
    else:
        pj = folder / "project.json"
        p = json.loads(pj.read_text(encoding="utf-8"))
        p["id"] = new
        pj.write_text(json.dumps(p, indent=2), encoding="utf-8")
