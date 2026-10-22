"""Publish page logic: readiness checks, publish render (trim + intro/outro cards), SRT,
series export package and cleanup (move unreferenced files to .trash, restore, empty).

Paths in PublishMeta are relative to the project folder. For episodes, the thumbnail may point
at a series cover as `../../covers/<file>` (the API also accepts the shortcut "cover").
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import config, metrics, storage
from .pipeline.assemble import FILL, FPS, X264, build_timeline, find_tool, media_duration, run
from .pipeline.common import Progress, all_shots, noop_progress
from .schemas import EpisodeSummary, Project, PublishMeta, Series, SeriesDetail

INTRO_S, OUTRO_S = 1.5, 2.0
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
AFMT = "aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"


class PublishError(ValueError):
    """Bad request (bad path, nothing to render…); the routes turn it into a 400."""


# ---------- paths / media ----------

def inside(root: Path, rel: str) -> Optional[Path]:
    """Resolve rel under root; None if it escapes root."""
    try:
        p = (root / rel).resolve()
        p.relative_to(root.resolve())
        return p
    except (ValueError, OSError):
        return None


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


_dur_cache: dict[str, tuple[float, int, Optional[float]]] = {}


def duration(path: Path) -> Optional[float]:
    """ffprobe duration, cached by mtime/size; None if unreadable."""
    try:
        st = path.stat()
    except OSError:
        return None
    hit = _dur_cache.get(str(path))
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    try:
        d: Optional[float] = round(media_duration(path), 2)
    except (RuntimeError, ValueError, FileNotFoundError, OSError):
        d = None
    _dur_cache[str(path)] = (st.st_mtime, st.st_size, d)
    return d


def media_file(path: Path, rel: str, probe: bool = True) -> dict:
    st = path.stat()
    return {"path": rel, "size": st.st_size, "modified": _iso(st.st_mtime),
            "duration_s": duration(path) if probe else None}


def media_list(root: Path, folder: str, pattern: str, probe: bool = True) -> list[dict]:
    d = root / folder
    if not d.exists():
        return []
    files = sorted(d.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return [media_file(p, f"{folder}/{p.name}", probe) for p in files
            if p.is_file() and not p.name.endswith(".clean.mp4")]  # editor sources, not outputs


def has_audio(path: Path) -> bool:
    out = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
               "-of", "csv=p=0", path])
    return bool(out.strip())


def _series(project: Project) -> Optional[Series]:
    if not project.series_id:
        return None
    try:
        return storage.load_series(project.series_id)
    except (FileNotFoundError, ValueError):
        return None


def cover_path(series: Optional[Series]) -> Optional[Path]:
    if series and series.cover:
        p = inside(storage.series_dir(series.id), series.cover)
        if p and p.is_file():
            return p
    return None


def cover_rel(series: Optional[Series]) -> Optional[str]:
    """Series cover as a path relative to an episode folder."""
    return f"../../{series.cover}" if cover_path(series) else None


# ---------- series detail (same shape as routes_series builds) ----------

def episode_summary(p: Project, series: Optional[Series] = None) -> EpisodeSummary:
    if series:
        try:  # one source of truth when the series router provides it
            from .routes_series import episode_summary as series_summary
            return series_summary(p, series)
        except ImportError:
            pass
    shots = all_shots(p) if p.story else []
    plan = next((e for e in (series.storyline if series else []) if e.number == p.episode_number), None)
    title = (p.story.title if p.story else None) or (plan.title if plan else None) or f"Episode {p.episode_number}"
    return EpisodeSummary(
        id=p.id, number=p.episode_number or 0, title=title, video_mode=p.video_mode, has_script=bool(p.story),
        shots=len(shots), keyframes=sum(1 for s in shots if s.keyframe),
        clips=sum(1 for s in shots if s.clip and (s.clip_model or "wan5b") == p.video_mode),
        voices=sum(1 for s in shots if all(ln.audio for ln in s.dialogue)),
        duration_s=p.story.duration_s if p.story else 0.0, output=p.output, publish_final=p.publish.final,
        ready=p.publish.ready, updated_at=p.updated_at)


def series_detail(series: Series, episodes: Optional[list[Project]] = None) -> SeriesDetail:
    eps = storage.list_episodes(series.id) if episodes is None else episodes
    return SeriesDetail(**series.model_dump(), episodes=[episode_summary(p, series) for p in eps])


# ---------- checks ----------

def _check(key, label, status, detail=None) -> dict:
    return {"key": key, "label": label, "status": status, "detail": detail}


def checks(project: Project) -> list[dict]:
    pdir = storage.project_dir(project.id)
    shots = all_shots(project) if project.story else []
    out = []
    if not shots:
        return [_check("script", "Script", "fail", "no script yet"),
                _check("output", "Final video", "fail", "nothing assembled yet")]
    out.append(_check("script", "Script", "ok", f"{len(shots)} shots, {project.story.duration_s:.0f}s planned"))

    kf_missing = [s.id for s in shots if not (s.keyframe and (pdir / s.keyframe).exists())]
    out.append(_check("keyframes", "Keyframes complete", "fail" if kf_missing else "ok",
                      f"missing: {', '.join(kf_missing[:8])}" if kf_missing else f"{len(shots)}/{len(shots)}"))

    low = [f"{s.id} ({s.qc_score})" for s in shots if s.qc_score is not None and s.qc_score < config.QC_MIN_SCORE]
    scored = sum(1 for s in shots if s.qc_score is not None)
    out.append(_check("qc", "Keyframe quality", "warn" if low else "ok",
                      f"below {config.QC_MIN_SCORE}: {', '.join(low[:8])}" if low
                      else (f"{scored} shots checked" if scored else "no QC scores")))

    if project.video_mode == "kenburns":
        out.append(_check("clips", "Clips match video mode", "ok", "pan/zoom mode, no clips needed"))
    else:
        good = [s for s in shots if s.clip and (s.clip_model or "wan5b") == project.video_mode
                and (pdir / s.clip).exists()]
        miss = len(shots) - len(good)
        out.append(_check("clips", "Clips match video mode", "warn" if miss else "ok",
                          f"{miss} of {len(shots)} shots have no {project.video_mode} clip (pan/zoom fallback)"
                          if miss else f"{len(shots)}/{len(shots)} {project.video_mode}"))

    lines = [ln for s in shots for ln in s.dialogue]
    unvoiced = [ln for ln in lines if not (ln.audio and (pdir / ln.audio).exists())]
    out.append(_check("voices", "Voices", "warn" if unvoiced else "ok",
                      f"{len(unvoiced)} of {len(lines)} lines without audio" if unvoiced
                      else f"{len(lines)} lines voiced"))

    outp = inside(pdir, project.output) if project.output else None
    if not (outp and outp.is_file()):
        out.append(_check("output", "Final video", "fail", "nothing assembled yet"))
    else:
        out.append(_check("output", "Final video", "ok", project.output))
        mt = outp.stat().st_mtime
        assets = [s.keyframe for s in shots] + [s.clip for s in shots] + [ln.audio for ln in lines] + [project.music]
        newer = [a for a in assets if a and (pdir / a).exists() and (pdir / a).stat().st_mtime > mt + 1]
        out.append(_check("fresh", "Output up to date", "warn" if newer else "ok",
                          f"{len(newer)} assets changed after the last assemble" if newer else None))
        d = duration(outp)
        if d is not None:
            t = project.target_seconds
            off = abs(d - t) / t
            out.append(_check("length", "Length vs target", "warn" if off > 0.2 else "ok",
                              f"{d:.0f}s vs {t}s target ({'+' if d >= t else '-'}{off * 100:.0f}%)"))

    meta = project.publish
    fin = inside(pdir, meta.final) if meta.final else None
    out.append(_check("publish", "Publish render", "ok" if fin and fin.is_file() else "warn",
                      meta.final if fin and fin.is_file() else "not rendered yet"))
    th = _thumb_path(project, meta.thumbnail)
    out.append(_check("thumbnail", "Thumbnail", "ok" if th else "warn",
                      meta.thumbnail if th else "no thumbnail selected"))
    missing_meta = [k for k in ("title", "caption", "hashtags") if not getattr(meta, k)]
    out.append(_check("metadata", "Title, caption, hashtags", "warn" if missing_meta else "ok",
                      f"missing: {', '.join(missing_meta)}" if missing_meta else None))
    return out


# ---------- publish metadata ----------

def _thumb_path(project: Project, rel: Optional[str]) -> Optional[Path]:
    """Existing image inside the project folder, or (episodes) inside the series covers/ folder."""
    if not rel:
        return None
    pdir = storage.project_dir(project.id)
    p = inside(pdir, rel)
    if p is None and project.series_id:
        covers = storage.series_dir(project.series_id) / "covers"
        try:
            p = (pdir / rel).resolve()
            p.relative_to(covers.resolve())
        except (ValueError, OSError):
            p = None
    return p if p and p.is_file() and p.suffix.lower() in IMAGE_EXT else None


def validate_meta(project: Project, meta: PublishMeta) -> PublishMeta:
    pdir = storage.project_dir(project.id)
    meta = meta.model_copy(deep=True)
    meta.hashtags = [h.strip() for h in meta.hashtags if h.strip()]
    src = None
    if meta.source:
        src = inside(pdir, meta.source)
        if not (src and src.is_file() and src.suffix.lower() == ".mp4"):
            raise PublishError("source must be an existing .mp4 inside the project")
    if meta.thumbnail == "cover":
        meta.thumbnail = cover_rel(_series(project))
        if not meta.thumbnail:
            raise PublishError("this project has no series cover")
    elif meta.thumbnail and not _thumb_path(project, meta.thumbnail):
        raise PublishError("thumbnail must be an existing image inside the project (or the series covers)")
    if meta.final:
        fin = inside(pdir, meta.final)
        if not (fin and fin.is_file() and fin.parent == (pdir / "publish").resolve()):
            raise PublishError("final must be an existing publish/*.mp4")
    if not src and project.output:
        src = inside(pdir, project.output)
    d = duration(src) if src and src.is_file() else None
    if d is not None and meta.trim_start + meta.trim_end > d - 0.5:
        raise PublishError(f"trim leaves less than 0.5 s of the {d:.1f}s video")
    return meta


def source_path(project: Project) -> Path:
    rel = project.publish.source or project.output
    if not rel:
        raise PublishError("assemble the episode first (no output video)")
    p = inside(storage.project_dir(project.id), rel)
    if not (p and p.is_file()):
        raise PublishError(f"source video not found: {rel}")
    return p


def episode_view(project: Project) -> dict:
    pdir = storage.project_dir(project.id)
    thumbs = []
    if c := cover_rel(_series(project)):
        thumbs.append(c)
    for s in all_shots(project) if project.story else []:
        if s.keyframe and s.keyframe not in thumbs and (pdir / s.keyframe).exists():
            thumbs.append(s.keyframe)
    thumbs += [f"publish/{p.name}" for p in sorted((pdir / "publish").glob("thumb_*"))
               if p.suffix.lower() in IMAGE_EXT] if (pdir / "publish").exists() else []
    return {"project": project.model_dump(), "checks": checks(project),
            "outputs": media_list(pdir, "output", "*.mp4"), "finals": media_list(pdir, "publish", "*.mp4"),
            "thumbnails": thumbs}


def series_view(series: Series) -> dict:
    eps = storage.list_episodes(series.id)
    return {"series": series_detail(series, eps).model_dump(), "episodes": [episode_view(p) for p in eps],
            "packages": media_list(storage.series_dir(series.id), "package", "*.zip", probe=False)}


# ---------- cards (ASS text, rendered by ffmpeg's ass filter) ----------

def _ass_text(s: str) -> str:
    return s.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def write_card_ass(path: Path, text: str, seconds: float) -> None:
    from .pipeline.assemble import W, H, ass_time
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Card,Arial,76,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,3,5,90,90,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    row = f"Dialogue: 0,{ass_time(0)},{ass_time(seconds + 1)},Card,,0,0,0,,{{\\fad(250,0)}}{text}\n"
    path.write_text(head + row, encoding="utf-8")


def intro_image(project: Project) -> Optional[Path]:
    """Series cover for episodes, else the first keyframe."""
    if c := cover_path(_series(project)):
        return c
    pdir = storage.project_dir(project.id)
    for s in all_shots(project) if project.story else []:
        if s.keyframe and (pdir / s.keyframe).is_file():
            return pdir / s.keyframe
    return None


def intro_text(project: Project) -> str:
    ep_title = _ass_text(project.publish.title or (project.story.title if project.story else ""))
    series = _series(project)
    if project.series_id:
        parts = [f"{{\\fs84}}{_ass_text(series.title or '') if series else ''}",
                 f"{{\\fs150\\c&H3CC8FF&}}EP {project.episode_number}", f"{{\\fs64\\c&HFFFFFF&\\b0}}{ep_title}"]
        return "\\N".join(p for p in parts if not p.endswith("}"))
    return f"{{\\fs96}}{ep_title or 'DramaGen'}"


def intro_seconds(project: Project) -> float:
    return INTRO_S if project.publish.intro_card and intro_image(project) else 0.0


# ---------- publish render ----------

def _render_sync(project: Project, progress_sync) -> tuple[str, dict]:
    pdir = storage.project_dir(project.id)
    meta = project.publish
    src = source_path(project)
    total = media_duration(src)
    start = min(meta.trim_start, total)
    length = total - meta.trim_end - start
    if length < 0.5:
        raise PublishError("trim leaves less than 0.5 s")
    work = pdir / "render" / "publish"
    work.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_tool("ffmpeg")
    silence = lambda s: ["-f", "lavfi", "-t", f"{s:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    still = lambda img, s: ["-loop", "1", "-framerate", str(FPS), "-t", f"{s:.3f}", "-i", img]
    norm = f"fps={FPS},format=yuv420p,setsar=1"
    inputs, filters, segs = [], [], []
    n = 0  # next input index

    intro = intro_image(project) if meta.intro_card else None
    if intro:
        write_card_ass(work / "intro.ass", intro_text(project), INTRO_S)
        inputs += still(intro, INTRO_S) + silence(INTRO_S)
        filters += [f"[{n}:v]{FILL},eq=brightness=-0.22:saturation=0.8,ass=intro.ass,{norm}[iv]",
                    f"[{n + 1}:a]{AFMT}[ia]"]
        segs.append("[iv][ia]")
        n += 2

    inputs += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", src]
    filters.append(f"[{n}:v]{FILL},{norm},setpts=PTS-STARTPTS[mv]")
    if has_audio(src):
        filters.append(f"[{n}:a]{AFMT},asetpts=PTS-STARTPTS[ma]")
        n += 1
    else:
        inputs += silence(length)
        filters.append(f"[{n + 1}:a]{AFMT}[ma]")
        n += 2
    segs.append("[mv][ma]")

    outro = False
    if meta.outro_card:
        progress_sync("Grabbing last frame", 0.1)
        last = work / "last.png"
        try:
            run([ffmpeg, "-y", "-v", "error", "-ss", f"{max(0.0, start + length - 0.25):.3f}", "-i", src,
                 "-frames:v", "1", "-update", "1", last])
            outro = last.is_file()
        except RuntimeError:
            outro = False
        if outro:
            text = f"{{\\fs88}}{_ass_text(meta.outro_text)}" if meta.outro_text.strip() else ""
            write_card_ass(work / "outro.ass", text, OUTRO_S)
            inputs += still(last, OUTRO_S) + silence(OUTRO_S)
            filters += [f"[{n}:v]{FILL},boxblur=20:2,eq=brightness=-0.25,ass=outro.ass,"
                        f"fade=t=out:st={OUTRO_S - 0.4:.2f}:d=0.4,{norm}[ov]",
                        f"[{n + 1}:a]{AFMT}[oa]"]
            segs.append("[ov][oa]")
            n += 2

    filters.append(f"{''.join(segs)}concat=n={len(segs)}:v=1:a=1[v][a]")
    out_dir = pdir / "publish"
    out_dir.mkdir(exist_ok=True)
    name = f"{datetime.now():%Y%m%d_%H%M%S}.mp4"
    progress_sync("Rendering publish version", 0.2)
    # cwd=work so the ass filters get plain relative paths (drive colons break filter syntax)
    run([ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(filters), "-map", "[v]", "-map", "[a]",
         *X264, "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out_dir / name], cwd=work)
    info = {"duration_s": round((INTRO_S if intro else 0) + length + (OUTRO_S if outro else 0), 2),
            "intro": bool(intro), "outro": outro, "source": src.relative_to(pdir.resolve()).as_posix()
            if src.is_relative_to(pdir.resolve()) else src.name}
    return f"publish/{name}", info


async def render_publish(project_id: str, progress: Progress = noop_progress) -> str:
    project = storage.load(project_id)  # jobs reload the project when they start
    loop = asyncio.get_running_loop()

    def progress_sync(msg, pct):
        asyncio.run_coroutine_threadsafe(progress(msg, pct), loop)

    with metrics.timed("publish", project.id, model="ffmpeg") as m:
        rel, info = await asyncio.to_thread(_render_sync, project, progress_sync)
        m.update(info)
    project = storage.load(project_id)
    project.publish.final = rel
    storage.save(project)
    await progress("Done", 1.0)
    return rel


# ---------- SRT ----------

def srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt_events(project: Project, raw: bool = False) -> list[tuple[float, float, str]]:
    """Dialogue timeline; unless raw, clipped to the trim and shifted by the intro card."""
    from . import editor  # late: editor imports the assembly helpers
    rel = project.publish.source or project.output
    events = [(s, e, None, t) for s, e, t in editor.source_captions(project, rel)] if rel else \
        [ev for ev in build_timeline(all_shots(project)) if ev[3]] if project.story else []
    if raw:
        return [(s, e, t) for s, e, _, t in events]
    meta = project.publish
    try:
        total = media_duration(source_path(project))
    except (PublishError, RuntimeError, ValueError, FileNotFoundError):
        total = project.story.duration_s if project.story else 0.0
    lo, hi = meta.trim_start, total - meta.trim_end
    shift = intro_seconds(project) - lo
    out = []
    for s, e, _, text in events:
        s2, e2 = max(s, lo), min(e, hi)
        if e2 - s2 >= 0.05:
            out.append((s2 + shift, e2 + shift, text))
    return out


def srt_text(project: Project, raw: bool = False) -> str:
    rows = [f"{i}\n{srt_time(s)} --> {srt_time(e)}\n{t.strip()}\n"
            for i, (s, e, t) in enumerate(srt_events(project, raw), 1)]
    return "\n".join(rows)


def safe_name(s: str, fallback: str = "untitled") -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", s).strip().rstrip(".")
    return re.sub(r"\s+", " ", s)[:80] or fallback


def slug(s: str, fallback: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or fallback


# ---------- series package ----------

def episode_video(p: Project) -> tuple[Optional[Path], bool]:
    """(video, is_publish_render): publish.final, else the assembled output."""
    pdir = storage.project_dir(p.id)
    for rel, final in ((p.publish.final, True), (p.output, False)):
        if rel and (f := inside(pdir, rel)) and f.is_file():
            return f, final
    return None, False


def _package_sync(series_id: str) -> tuple[str, dict]:
    series = storage.load_series(series_id)
    eps = storage.list_episodes(series_id)
    sdir = storage.series_dir(series_id)
    pkg = sdir / "package"
    pkg.mkdir(exist_ok=True)
    dest = pkg / f"{slug(series.title or '', series_id)}_{datetime.now():%Y%m%d_%H%M%S}.zip"
    tmp = dest.with_name(dest.name + ".tmp")
    meta = {"series": {"id": series.id, "title": series.title, "logline": series.logline,
                       "synopsis": series.synopsis, "genre": series.genre}, "episodes": []}
    included = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        for p in eps:
            video, final = episode_video(p)
            title = p.publish.title or (p.story.title if p.story else "") or f"Episode {p.episode_number}"
            n = f"EP{(p.episode_number or 0):02d}"
            entry = {"number": p.episode_number, "title": title, "caption": p.publish.caption,
                     "hashtags": p.publish.hashtags, "ready": p.publish.ready, "duration_s": None,
                     "file": None, "subtitles": None, "publish_render": final}
            if video:
                entry["file"] = f"{n} - {safe_name(title)}.mp4"
                entry["duration_s"] = duration(video)
                z.write(video, entry["file"])
                entry["subtitles"] = f"{n}.srt"
                z.writestr(entry["subtitles"], srt_text(p, raw=not final))
                included += 1
            meta["episodes"].append(entry)
        if c := cover_path(series):
            z.write(c, f"cover{c.suffix.lower()}")
            meta["cover"] = f"cover{c.suffix.lower()}"
        z.writestr("metadata.json", json.dumps(meta, indent=2, ensure_ascii=False))
    if not included:
        tmp.unlink(missing_ok=True)
        raise PublishError("no episode has a video yet")
    tmp.replace(dest)
    return f"package/{dest.name}", {"episodes": included, "bytes": dest.stat().st_size}


async def build_package(series_id: str, progress: Progress = noop_progress) -> str:
    await progress("Packing episodes", 0.1)
    with metrics.timed("package", series_id, model="zip") as m:
        rel, info = await asyncio.to_thread(_package_sync, series_id)
        m.update(info)
    await progress("Done", 1.0)
    return rel


# ---------- cleanup ----------

PROJECT_SKIP = {"music", "episodes", ".trash"}
SERIES_CATEGORIES = ("characters", "covers", "locations", "package")
TRASH = ".trash"


def owner_dir(kind: str, oid: str) -> Path:
    """Folder of a project/episode or series; FileNotFoundError if it doesn't exist."""
    if kind == "project":
        storage.load(oid)
        return storage.project_dir(oid).resolve()
    if kind == "series":
        storage.load_series(oid)
        return storage.series_dir(oid).resolve()
    raise PublishError("kind must be project or series")


def _sheet_refs(chars) -> list[str]:
    """Portraits plus every reference-sheet view of every look."""
    refs = []
    for c in chars:
        refs += [c.portrait, *c.sheet.values()]
        for lk in c.looks:
            refs += list(lk.sheet.values())
    return refs


def _with_siblings(rels) -> list[str]:
    """An output keeps its clean copy and captions (editor sources) alive."""
    out = []
    for r in rels:
        out.append(r)
        if r and r.endswith(".mp4") and not r.endswith(".clean.mp4"):
            out += [r[:-4] + ".clean.mp4", r[:-4] + ".captions.json"]
    return out


def _project_refs(p: Project) -> list[str]:
    refs = _with_siblings([p.output, p.music, p.publish.source, p.publish.final, p.publish.thumbnail])
    if p.edit:
        refs += _with_siblings([p.edit.source, p.edit.output])
    if p.story:
        refs += _sheet_refs(p.story.characters)
        for s in all_shots(p):
            refs += [s.keyframe, s.clip] + [ln.audio for ln in s.dialogue]
    return [r for r in refs if r]


def referenced(kind: str, oid: str, root: Path) -> set[Path]:
    """Absolute paths referenced by project.json (or series.json + its episodes)."""
    out: set[Path] = set()

    def add(base: Path, rels):
        for r in rels:
            try:
                out.add((base / r).resolve())
            except OSError:
                continue

    if kind == "project":
        add(root, _project_refs(storage.load(oid)))
    else:
        s = storage.load_series(oid)
        add(root, [r for r in _sheet_refs(s.characters) if r] + ([s.cover] if s.cover else [])
            + [loc.plate for loc in s.locations if loc.plate])
        for p in storage.list_episodes(oid):  # episodes may point into the series folder (cover thumbnail)
            add(storage.project_dir(p.id).resolve(), _project_refs(p))
        zips = sorted((root / "package").glob("*.zip"), key=lambda f: f.stat().st_mtime) \
            if (root / "package").exists() else []
        if zips:  # keep the latest export
            out.add(zips[-1].resolve())
    return out


def categories(kind: str, root: Path) -> list[str]:
    if kind == "series":
        return [c for c in SERIES_CATEGORIES if (root / c).is_dir()]
    return sorted(d.name for d in root.iterdir() if d.is_dir() and d.name not in PROJECT_SKIP)


def _files(d: Path):
    for dirpath, _dirs, names in os.walk(d):
        for name in names:
            yield Path(dirpath) / name


def _dir_bytes(d: Path) -> int:
    total = 0
    for f in _files(d) if d.exists() else []:
        try:
            total += f.stat().st_size
        except OSError:
            continue
    return total


def scan(kind: str, oid: str) -> tuple[Path, list[dict]]:
    """(root, groups) where each file has path (relative to root), size, referenced, category."""
    root = owner_dir(kind, oid)
    refs = referenced(kind, oid, root)
    groups = []
    for cat in categories(kind, root):
        files = []
        for f in sorted(_files(root / cat)):
            try:
                size = f.stat().st_size
            except OSError:
                continue
            ref = cat == "compare" or (cat != "render" and f.resolve() in refs)
            files.append({"path": f.relative_to(root).as_posix(), "size": size, "referenced": ref})
        groups.append({"category": cat, "files": files, "bytes": sum(x["size"] for x in files),
                       "unused_bytes": sum(x["size"] for x in files if not x["referenced"])})
    return root, groups


def report(kind: str, oid: str, **extra) -> dict:
    root, groups = scan(kind, oid)
    return {"groups": groups, "total_bytes": sum(g["bytes"] for g in groups),
            "unused_bytes": sum(g["unused_bytes"] for g in groups), "trash_bytes": _dir_bytes(root / TRASH), **extra}


def _prune(d: Path, stop: Path) -> None:
    """Remove empty folders below d up to (not including) stop."""
    while d != stop and d.is_relative_to(stop):
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


def move_to_trash(kind: str, oid: str, cats: Optional[list[str]] = None, paths: Optional[list[str]] = None) -> dict:
    """Move unreferenced files (by category, or listed paths; compare/ only when listed) to .trash/<ts>/."""
    if not cats and not paths:
        raise PublishError("pick categories or paths to clean up")
    root, groups = scan(kind, oid)
    known = {f["path"]: (g["category"], f["referenced"]) for g in groups for f in g["files"]}
    chosen = set()
    for g in groups:
        if cats and g["category"] in cats:
            chosen |= {f["path"] for f in g["files"] if not f["referenced"]}
    for p in paths or []:
        p = p.replace("\\", "/").lstrip("/")
        if p in known and (not known[p][1] or known[p][0] == "compare"):
            chosen.add(p)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    batch = root / TRASH / stamp
    k = 1
    while batch.exists():
        batch, k = root / TRASH / f"{stamp}_{k}", k + 1
    moved = 0
    for rel in sorted(chosen):
        src = inside(root, rel)
        if src is None or not src.is_file() or src.name in ("project.json", "series.json") \
                or src.is_relative_to(root / TRASH):
            continue
        dest = batch / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        _prune(src.parent, root / rel.split("/")[0])
        moved += 1
    return report(kind, oid, moved=moved)


def restore_trash(kind: str, oid: str) -> dict:
    """Move trashed files back, newest batch first; existing files are never overwritten."""
    root = owner_dir(kind, oid)
    trash = root / TRASH
    restored = conflicts = 0
    allowed = set(SERIES_CATEGORIES) if kind == "series" else None
    for batch in sorted((d for d in trash.iterdir() if d.is_dir()), reverse=True) if trash.exists() else []:
        for f in sorted(_files(batch)):
            rel = f.relative_to(batch).as_posix()
            top = rel.split("/")[0]
            dest = inside(root, rel)
            if dest is None or "/" not in rel or top in PROJECT_SKIP or (allowed and top not in allowed):
                continue
            if dest.exists():
                conflicts += 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dest))
            _prune(f.parent, trash)
            restored += 1
        _prune(batch, trash)
    _prune(trash, root)
    return report(kind, oid, restored=restored, conflicts=conflicts)


def empty_trash(kind: str, oid: str) -> dict:
    root = owner_dir(kind, oid)
    trash = root / TRASH
    if trash.exists():
        shutil.rmtree(trash)
    return report(kind, oid)
