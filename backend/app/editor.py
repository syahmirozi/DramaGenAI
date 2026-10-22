"""Video editor (Publish page): an edit list over one source video, rendered with ffmpeg.

Clips are pieces of the source in timeline order. Each has a trim (src_in/src_out), a speed (< 1 = slow
motion), a colour filter, a transition into it and an optional freeze on its last frame. Texts and the
dialogue captions (re-timed through cuts and speed) are burned in as ASS subtitles. The result is
output/edit_<ts>.mp4 with its captions next to it; it becomes the publish source.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import metrics, storage
from .pipeline.assemble import FILL, FPS, X264, ass_time, build_timeline, find_tool, media_duration, run
from .pipeline.common import Progress, all_shots, noop_progress
from .schemas import Edit, EditClip, EditText, Project

log = logging.getLogger(__name__)

FILTERS = {
    "none": "",
    "bw": "hue=s=0,eq=contrast=1.1",
    "warm": "colorbalance=rs=0.08:gs=0.02:bs=-0.08",
    "cool": "colorbalance=rs=-0.06:gs=0.0:bs=0.08",
    "vintage": "curves=preset=vintage",
    "dramatic": "eq=contrast=1.25:saturation=0.85,vignette=PI/5",
    "vivid": "eq=saturation=1.35:contrast=1.08",
    "faded": "eq=saturation=0.35:brightness=0.02",   # the "colour drains out" freeze ending
}
XFADE = {"fade": "fadeblack", "crossfade": "fade", "white_flash": "fadewhite",
         "slide_left": "slideleft", "slide_up": "slideup", "zoom": "zoomin"}
AFMT = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


class EditError(ValueError):
    pass


# ---------- timeline math ----------

def clip_len(c: EditClip) -> float:
    return (c.src_out - c.src_in) / c.speed + c.freeze_s


def overlap(prev_len: float, cur_len: float, c: EditClip) -> float:
    """Seconds the transition into `c` overlaps the previous clip (0 for a cut)."""
    if c.transition == "cut":
        return 0.0
    return round(min(c.transition_s, prev_len / 2, cur_len / 2), 3)


def layout(edit: Edit) -> list[tuple[EditClip, float, float, float]]:
    """(clip, timeline start, length, transition overlap) in order."""
    out, t, prev = [], 0.0, None
    for c in edit.clips:
        n = clip_len(c)
        td = overlap(prev, n, c) if prev is not None else 0.0
        start = t - td
        out.append((c, start, n, td))
        t, prev = start + n, n
    return out


def total_length(edit: Edit) -> float:
    lay = layout(edit)
    return round(lay[-1][1] + lay[-1][2], 3) if lay else 0.0


def map_captions(caps: list[tuple[float, float, str]], edit: Edit) -> list[tuple[float, float, str]]:
    """Source-time captions -> edited timeline (each clip shows the lines inside its trim)."""
    out = []
    for c, start, _, _ in layout(edit):
        for s, e, text in caps:
            s2, e2 = max(s, c.src_in), min(e, c.src_out)
            if e2 - s2 >= 0.15:
                out.append((round(start + (s2 - c.src_in) / c.speed, 3), round(start + (e2 - c.src_in) / c.speed, 3), text))
    return sorted(out)


# ---------- sources ----------

def _inside(pdir: Path, rel: str) -> Optional[Path]:
    try:
        p = (pdir / rel).resolve()
        p.relative_to(pdir.resolve())
        return p
    except (ValueError, OSError):
        return None


def clean_of(rel: Optional[str]) -> Optional[str]:
    return rel[:-4] + ".clean.mp4" if rel and rel.endswith(".mp4") and not rel.endswith(".clean.mp4") else rel


def source_captions(project: Project, rel: str) -> list[tuple[float, float, str]]:
    """Captions of a source video: its captions.json, else the dialogue timeline of the assembled cut."""
    pdir = storage.project_dir(project.id)
    base = rel[:-len(".clean.mp4")] if rel.endswith(".clean.mp4") else rel[:-4]
    p = _inside(pdir, base + ".captions.json")
    if p and p.is_file():
        return [tuple(x) for x in json.loads(p.read_text(encoding="utf-8"))]
    if project.story and base + ".mp4" == project.output:
        return [(s, e, t) for s, e, _, t in build_timeline(all_shots(project)) if t]
    return []


def default_edit(project: Project) -> Edit:
    """One clip per shot of the latest assembled cut (the clean copy when there is one)."""
    if not project.output:
        raise EditError("assemble the episode first (no output video)")
    pdir = storage.project_dir(project.id)
    clean = clean_of(project.output)
    source = clean if clean and (pdir / clean).is_file() else project.output
    total = media_duration(pdir / source)
    clips, t = [], 0.0
    for sh in all_shots(project) if project.story else []:
        end = min(total, t + sh.duration_s)
        if end - t >= 0.2:
            clips.append(EditClip(id=uuid.uuid4().hex[:8], label=sh.id, src_in=round(t, 3), src_out=round(end, 3)))
        t = end
    if not clips or total - t > 0.5:  # no story, or the cut is longer than the shots
        clips.append(EditClip(id=uuid.uuid4().hex[:8], label="rest" if clips else "all",
                              src_in=round(t if clips else 0.0, 3), src_out=round(total, 3)))
    return Edit(source=source, clips=clips)


def validate(project: Project, edit: Edit) -> float:
    """Check the edit against its source; returns the source duration."""
    pdir = storage.project_dir(project.id)
    src = _inside(pdir, edit.source)
    if not (src and src.is_file() and edit.source.startswith("output/")):
        raise EditError(f"source must be an existing output/*.mp4: {edit.source}")
    dur = media_duration(src)
    ids = set()
    for c in edit.clips:
        if c.id in ids:
            raise EditError(f"duplicate clip id {c.id}")
        ids.add(c.id)
        if c.src_out > dur + 0.05 or c.src_out - c.src_in < 0.2:
            raise EditError(f"clip {c.label or c.id}: trim must be at least 0.2 s inside 0–{dur:.1f} s")
    total = total_length(edit)
    for t in edit.texts:
        if t.end <= t.start or t.start >= total:
            raise EditError(f"text '{t.text[:20]}' must start before {total:.1f} s and end after it starts")
    return dur


# ---------- render ----------

def atempo(speed: float) -> str:
    """Audio speed as an atempo chain (each step within 0.5–2)."""
    steps, s = [], speed
    while s < 0.5:
        steps.append(0.5)
        s /= 0.5
    while s > 2.0:
        steps.append(2.0)
        s /= 2.0
    steps.append(s)
    return ",".join(f"atempo={x:.4f}" for x in steps if abs(x - 1.0) > 1e-4) or "anull"


def has_audio(path: Path) -> bool:
    out = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
               "-of", "csv=p=0", path])
    return bool(out.strip())


def render_segment(src: Path, c: EditClip, audio: bool, dest: Path) -> float:
    """One clip as a normalized 1080x1920@24 segment with stereo audio. Returns its length."""
    n = clip_len(c)
    args = [find_tool("ffmpeg"), "-y", "-v", "error", "-ss", f"{c.src_in:.3f}", "-t", f"{c.src_out - c.src_in:.3f}",
            "-i", src]
    vf = [f"setpts=(PTS-STARTPTS)/{c.speed:.4f}", FILL, f"fps={FPS}"]
    if FILTERS[c.filter]:
        vf.append(FILTERS[c.filter])
    if c.freeze_s:
        vf.append(f"tpad=stop_mode=clone:stop_duration={c.freeze_s:.3f}")
    vf += ["format=yuv420p", "settb=AVTB"]
    if audio and not c.mute:
        af = f"asetpts=PTS-STARTPTS,{atempo(c.speed)},{AFMT},apad"
        amap = "0:a"
    else:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        af, amap = AFMT, "1:a"
    run([*args, "-map", "0:v", "-map", amap, "-vf", ",".join(vf), "-af", af, "-t", f"{n:.3f}",
         *X264, "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", dest])
    return n


def join(segs: list[Path], edit: Edit, work: Path, dest: Path) -> None:
    """Chain the segments with cuts (concat) or transitions (xfade + acrossfade)."""
    if len(segs) == 1:
        run([find_tool("ffmpeg"), "-y", "-v", "error", "-i", segs[0], "-c", "copy", dest])
        return
    lay = layout(edit)
    inputs = [a for s in segs for a in ("-i", s.name)]
    filters, v, a = [], "[0:v]", "[0:a]"
    t = lay[0][2]
    for i in range(1, len(segs)):
        c, _, n, td = lay[i]
        if td <= 0:
            filters.append(f"{v}{a}[{i}:v][{i}:a]concat=n=2:v=1:a=1[v{i}][a{i}]")
            t += n
        else:
            filters.append(f"{v}[{i}:v]xfade=transition={XFADE[c.transition]}:duration={td:.3f}:"
                           f"offset={t - td:.3f}[v{i}]")
            filters.append(f"{a}[{i}:a]acrossfade=d={td:.3f}[a{i}]")
            t += n - td
        v, a = f"[v{i}]", f"[a{i}]"
    run([find_tool("ffmpeg"), "-y", "-v", "error", *inputs, "-filter_complex", ";".join(filters),
         "-map", v, "-map", a, *X264, "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", dest.name], cwd=work)


TEXT_STYLES = """Style: Default,Arial,68,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,5,2,2,90,90,380,1
Style: caption,Arial,64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,3,4,0,2,90,90,520,1
Style: title,Arial Black,112,&H0037C8FF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,2,0,1,7,3,8,80,80,240,1
Style: name,Arial,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,-1,0,0,0,100,100,1,0,3,14,0,1,80,80,0,1
Style: big,Arial Black,128,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,8,4,5,60,60,0,1"""
POS = {"top": "\\an8", "middle": "\\an5", "bottom": "\\an2", "lower_third": "\\an1\\pos(80,1480)"}


def _ass_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def write_ass(texts: list[EditText], caps: list[tuple[float, float, str]], path: Path, w: int = 1080, h: int = 1920) -> None:
    rows = [f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Default,,0,0,0,,{_ass_text(t)}" for s, e, t in caps]
    for t in texts:
        tags = "{" + POS[t.position] + "\\fad(200,200)}"
        rows.append(f"Dialogue: 1,{ass_time(t.start)},{ass_time(t.end)},{t.style},,0,0,0,,{tags}{_ass_text(t.text)}")
    path.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{TEXT_STYLES}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(rows) + "\n", encoding="utf-8")


def render_sync(project: Project, progress_sync) -> tuple[str, dict]:
    edit = project.edit
    if not edit:
        raise EditError("nothing to render: save an edit first")
    validate(project, edit)
    pdir = storage.project_dir(project.id)
    src = pdir / edit.source
    work = pdir / "render" / "edit"
    work.mkdir(parents=True, exist_ok=True)
    audio = has_audio(src)
    segs = []
    for i, c in enumerate(edit.clips):
        progress_sync(f"Clip {i + 1}/{len(edit.clips)} ({c.label or c.id})", 0.75 * i / len(edit.clips))
        seg = work / f"seg_{i:03d}.mp4"
        render_segment(src, c, audio, seg)
        segs.append(seg)
    progress_sync("Joining clips and transitions", 0.78)
    join(segs, edit, work, work / "joined.mp4")
    total = total_length(edit)
    caps = map_captions(source_captions(project, edit.source), edit) if edit.captions else []
    caps = [(s, min(e, total), t) for s, e, t in caps if s < total]
    write_ass(edit.texts, caps, work / "edit.ass")
    progress_sync("Burning text and captions", 0.9)
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    out_dir = pdir / "output"
    out_dir.mkdir(exist_ok=True)
    name = f"edit_{stamp}.mp4"
    run([find_tool("ffmpeg"), "-y", "-v", "error", "-i", "joined.mp4", "-vf", "ass=edit.ass", *X264,
         "-c:a", "copy", "-movflags", "+faststart", "-t", f"{total:.3f}", str(out_dir / name)], cwd=work)
    (out_dir / f"edit_{stamp}.captions.json").write_text(json.dumps([[s, e, t] for s, e, t in caps]), encoding="utf-8")
    return f"output/{name}", {"duration_s": total, "clips": len(edit.clips), "texts": len(edit.texts)}


async def render(project_id: str, progress: Progress = noop_progress) -> str:
    project = storage.load(project_id)
    loop = asyncio.get_running_loop()

    def progress_sync(msg, pct):
        asyncio.run_coroutine_threadsafe(progress(msg, pct), loop)

    with metrics.timed("edit", project.id, model="ffmpeg", clips=len(project.edit.clips) if project.edit else 0) as m:
        rel, info = await asyncio.to_thread(render_sync, project, progress_sync)
        m.update(info)
    project = storage.load(project_id)  # keep edits made while rendering
    if project.edit:
        project.edit.output = rel
    project.publish.source = rel     # publish from the edited cut
    storage.save(project)
    await progress("Edit rendered", 1.0)
    return rel
