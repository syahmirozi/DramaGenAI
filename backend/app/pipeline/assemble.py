"""Stage 4: ffmpeg assembly -> 1080x1920 MP4 with voices, burned subtitles and optional music.

Per shot a silent segment of exactly the shot's duration is rendered (Wan clip slowed a bit
and held on its last frame if short; or a Ken Burns pan/zoom over the keyframe), segments are
concatenated, then the dialogue timeline + subtitles + music are laid on top.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import json
from datetime import datetime
from pathlib import Path

from .. import config, metrics, storage
from ..schemas import Project, Shot
from .common import Progress, all_shots, noop_progress
from .voice import LEAD_IN_S, LINE_GAP_S

log = logging.getLogger(__name__)
W, H, FPS = config.OUT_W, config.OUT_H, config.OUT_FPS
MAX_SLOWDOWN = 1.5
X264 = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]


def find_tool(name: str) -> str:
    bundled = config.BUNDLE_DIR / "bin" / f"{name}.exe"  # the desktop installer ships ffmpeg/ffprobe
    if config.FROZEN and bundled.exists():
        return str(bundled)
    found = shutil.which(name)
    if found:
        return found
    links = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
    if links.exists():
        return str(links)
    raise FileNotFoundError(f"{name} not found; install ffmpeg (winget install Gyan.FFmpeg)")


def run(args: list, cwd: Path | None = None) -> str:
    p = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"{Path(args[0]).name} failed: {p.stderr[-1500:]}")
    return p.stdout


def media_duration(path: Path) -> float:
    out = run([find_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", path])
    return float(out.strip())


FILL = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"


def segment_from_clip(clip: Path, dur: float, dest: Path, offset: float | None = None) -> None:
    """offset: the shot's window inside a scene clip (cut as is, held on the last frame if short)."""
    if offset is not None:
        vf = f"fps={FPS},{FILL},tpad=stop_mode=clone:stop_duration={dur:.2f}"
        run([find_tool("ffmpeg"), "-y", "-v", "error", "-ss", f"{offset:.3f}", "-i", clip, "-vf", vf,
             "-t", f"{dur:.3f}", "-an", *X264, dest])
        return
    length = media_duration(clip)
    slow = min(MAX_SLOWDOWN, max(1.0, dur / length))
    vf = f"setpts={slow:.4f}*PTS,fps={FPS},{FILL},tpad=stop_mode=clone:stop_duration={dur:.2f}"
    run([find_tool("ffmpeg"), "-y", "-v", "error", "-i", clip, "-vf", vf, "-t", f"{dur:.3f}", "-an", *X264, dest])


END_CARD_S = 3.0  # ads end on a card: logo, brand/product and the call to action


def segment_end_card(bg: Path, dest: Path, work: Path, *, logo: Path | None, title: str, cta: str,
                     dur: float = END_CARD_S) -> None:
    """The ad's end card over a blurred, darkened background (product photo or last keyframe)."""
    from ..publish import _ass_text, write_card_ass
    text = rf"{{\fs96}}{_ass_text(title)}" if title.strip() else ""
    if cta.strip():
        text += (r"\N" if text else "") + rf"{{\fs60}}{_ass_text(cta)}"
    write_card_ass(work / "endcard.ass", rf"{{\pos({W // 2},{int(H * (0.64 if logo else 0.5))})}}{text}", dur)
    frames = max(1, round(dur * FPS))
    args = [find_tool("ffmpeg"), "-y", "-v", "error", "-loop", "1", "-i", bg]
    graph = f"[0:v]{FILL},boxblur=20:2,eq=brightness=-0.3[base]"
    last = "base"
    if logo:
        args += ["-loop", "1", "-i", logo]
        graph += (f";[1:v]scale=w={int(W * 0.55)}:h={int(H * 0.25)}:force_original_aspect_ratio=decrease[lg]"
                  f";[base][lg]overlay=(W-w)/2:{int(H * 0.38)}-h/2[logo]")
        last = "logo"
    graph += f";[{last}]ass=endcard.ass,fps={FPS},format=yuv420p[v]"
    run([*args, "-filter_complex", graph, "-map", "[v]", "-frames:v", frames, "-an", *X264, dest], cwd=work)


def clip_audio_window(clip: Path, offset: float, dur: float, dest: Path) -> bool:
    """The scene clip's own sound for one shot window; False if the clip has no audio."""
    try:
        run([find_tool("ffmpeg"), "-y", "-v", "error", "-ss", f"{offset:.3f}", "-t", f"{dur:.3f}", "-i", clip,
             "-vn", "-ac", "2", "-ar", "48000", dest])
        return dest.is_file() and dest.stat().st_size > 1000
    except RuntimeError:
        return False


def has_audio(clip: Path) -> bool:
    """The clip carries a sound track (LTX-2.3, cloud models with audio)."""
    try:
        out = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                   "-of", "csv=p=0", clip])
        return bool(out.strip())
    except RuntimeError:
        return False


KB_MOVES = [
    # (zoom expr, x expr, y expr) — `p` = progress 0..1
    ("1+0.10*{p}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),            # push in
    ("1.10-0.10*{p}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),         # pull out
    ("1.08", "(iw-iw/zoom)*{p}", "ih/2-(ih/zoom/2)"),                   # pan right
    ("1.08", "(iw-iw/zoom)*(1-{p})", "ih/2-(ih/zoom/2)"),               # pan left
]


def segment_from_image(image: Path, dur: float, dest: Path, move: int) -> None:
    frames = max(1, round(dur * FPS))
    p = f"(on/{frames})"
    z, x, y = (e.format(p=p) for e in KB_MOVES[move % len(KB_MOVES)])
    vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS},setsar=1")
    run([find_tool("ffmpeg"), "-y", "-v", "error", "-loop", "1", "-i", image, "-vf", vf,
         "-frames:v", frames, "-an", *X264, dest])


def ass_time(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def build_timeline(shots: list[Shot], spoken: frozenset[str] = frozenset()) -> list[tuple[float, float, Path | str | None, str]]:
    """(start, end, audio rel path, text) for every voiced line. Shots in `spoken` get their dialogue from
    the clip itself: their lines become subtitles spread over the shot (no audio)."""
    events, t = [], 0.0
    for shot in shots:
        if shot.id in spoken:
            lines = [ln for ln in shot.dialogue if ln.text]
            span = max(0.5, shot.duration_s - LEAD_IN_S)
            for i, ln in enumerate(lines):
                s0 = t + LEAD_IN_S + span * i / len(lines)
                events.append((s0, s0 + span / len(lines), None, ln.text))
            t += shot.duration_s
            continue
        cursor = t + LEAD_IN_S
        for ln in shot.dialogue:
            if ln.audio and ln.audio_s:
                events.append((cursor, cursor + ln.audio_s, ln.audio, ln.text))
                cursor += ln.audio_s + LINE_GAP_S
        t += shot.duration_s
    return events


def write_ass(events, path: Path) -> None:
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,68,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,5,2,2,90,90,380,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    rows = [f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Default,,0,0,0,,{txt.replace(chr(10), ' ')}"
            for s, e, _, txt in events if txt]
    path.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")


SFX_VOLUME = 0.5    # Foley sits under the dialogue (1.6) and over the score (0.12)


def mix_audio(events, total: float, pdir: Path, music: Path | None, dest: Path,
              sfx: list[tuple[float, float, Path]] | None = None) -> None:
    """events: dialogue (start, end, rel, text); sfx: (start, length, file) per shot."""
    ffmpeg = find_tool("ffmpeg")
    args = [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    filters, labels = [], ["[0:a]"]
    events = [e for e in events if e[2]]  # subtitle-only events carry no audio
    for i, (start, _, rel, _) in enumerate(events, 1):
        args += ["-i", pdir / rel]
        ms = int(start * 1000)
        filters.append(f"[{i}:a]aresample=48000,adelay={ms}|{ms},volume=1.6[v{i}]")
        labels.append(f"[v{i}]")
    for j, (start, length, path) in enumerate(sfx or [], len(events) + 1):
        args += ["-i", path]
        ms = int(start * 1000)
        filters.append(f"[{j}:a]aresample=48000,atrim=0:{length:.3f},afade=t=out:st={max(0, length - 0.3):.3f}:d=0.3,"
                       f"adelay={ms}|{ms},volume={SFX_VOLUME}[s{j}]")
        labels.append(f"[s{j}]")
    if music:
        idx = len(events) + len(sfx or []) + 1
        args += ["-stream_loop", "-1", "-i", music]
        filters.append(f"[{idx}:a]aresample=48000,volume=0.12,afade=t=out:st={max(0, total - 2):.2f}:d=2[m]")
        labels.append("[m]")
    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first,"
                   f"alimiter=limit=0.95[out]")
    args += ["-filter_complex", ";".join(filters), "-map", "[out]", "-t", f"{total:.3f}",
             "-c:a", "aac", "-b:a", "192k", dest]
    run(args)


def _assemble_sync(project: Project, progress_sync) -> str:
    pdir = storage.project_dir(project.id)
    work = pdir / "render"
    work.mkdir(parents=True, exist_ok=True)
    shots = all_shots(project)
    if not shots or not all(s.keyframe for s in shots):
        raise ValueError("every shot needs a keyframe before assembly")

    segs, spoken, clip_sound, sfx, t = [], set(), [], [], 0.0
    for i, shot in enumerate(shots):
        progress_sync(f"Rendering {shot.id} ({i + 1}/{len(shots)})", 0.8 * i / len(shots))
        seg = work / f"seg_{shot.id}.mp4"
        use_clip = project.video_mode != "kenburns" and shot.clip and (pdir / shot.clip).exists()
        if use_clip:
            segment_from_clip(pdir / shot.clip, shot.duration_s, seg, shot.clip_offset_s)
            if shot.clip_audio and shot.clip_offset_s is not None:
                wav = work / f"aud_{shot.id}.wav"
                if clip_audio_window(pdir / shot.clip, shot.clip_offset_s, shot.duration_s, wav):
                    spoken.add(shot.id)
                    clip_sound.append((t, t + shot.duration_s, wav, ""))
        else:
            segment_from_image(pdir / shot.keyframe, shot.duration_s, seg, i)
        if use_clip and shot.id not in spoken:
            if shot.sfx and (pdir / shot.sfx).is_file():  # Foley rendered for this clip
                sfx.append((t, shot.duration_s, pdir / shot.sfx))
            elif shot.clip_offset_s is None and has_audio(pdir / shot.clip):  # the model's own sound (LTX-2.3)
                wav = work / f"amb_{shot.id}.wav"
                if clip_audio_window(pdir / shot.clip, 0.0, shot.duration_s, wav):
                    sfx.append((t, shot.duration_s, wav))
        segs.append(seg)
        t += shot.duration_s

    card = 0.0
    if project.format == "ad":  # end card after the last shot; the music plays under it
        from . import formats
        brief = formats.brief_of(project)
        bg = formats.product_photo(project) or pdir / shots[-1].keyframe
        seg = work / "seg_endcard.mp4"
        segment_end_card(bg, seg, work, logo=formats.logo(project),
                         title=" ".join(x for x in (brief.brand, brief.product) if x) if brief else "",
                         cta=brief.cta if brief else "")
        segs.append(seg)
        card = END_CARD_S

    progress_sync("Joining shots", 0.82)
    (work / "concat.txt").write_text("".join(f"file '{s.name}'\n" for s in segs), encoding="utf-8")
    run([find_tool("ffmpeg"), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "concat.txt",
         "-c", "copy", "video.mp4"], cwd=work)

    progress_sync("Mixing audio", 0.86)
    total = sum(s.duration_s for s in shots) + card
    events = build_timeline(shots, frozenset(spoken))
    music = pdir / project.music if project.music and (pdir / project.music).exists() else None
    mix_audio(events + clip_sound, total, pdir, music, work / "audio.m4a", sfx=sfx)
    write_ass(events, work / "subs.ass")

    progress_sync("Burning subtitles", 0.9)
    out_dir = pdir / "output"
    out_dir.mkdir(exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    name = f"{stamp}.mp4"
    # editor sources: the same cut without burned subtitles + the subtitle timeline
    run([find_tool("ffmpeg"), "-y", "-v", "error", "-i", "video.mp4", "-i", "audio.m4a", "-c", "copy",
         "-movflags", "+faststart", "-t", f"{total:.3f}", str(out_dir / f"{stamp}.clean.mp4")], cwd=work)
    (out_dir / f"{stamp}.captions.json").write_text(
        json.dumps([[round(s, 3), round(e, 3), txt] for s, e, _, txt in events if txt]), encoding="utf-8")
    # cwd=work so the ass filter gets a plain relative path (Windows drive colons break filter syntax)
    run([find_tool("ffmpeg"), "-y", "-v", "error", "-i", "video.mp4", "-i", "audio.m4a",
         "-vf", "ass=subs.ass", *X264, "-c:a", "copy", "-movflags", "+faststart",
         "-t", f"{total:.3f}", str(out_dir / name)], cwd=work)
    return f"output/{name}"


async def assemble(project: Project, *, progress: Progress = noop_progress) -> str:
    loop = asyncio.get_running_loop()

    def progress_sync(msg, pct):
        asyncio.run_coroutine_threadsafe(progress(msg, pct), loop)

    n_shots = len(all_shots(project)) if project.story else 0
    with metrics.timed("assemble", project.id, model="ffmpeg", video_mode=project.video_mode, shots=n_shots) as m:
        rel = await asyncio.to_thread(_assemble_sync, project, progress_sync)
        m["duration_s"] = round(sum(s.duration_s for s in all_shots(project)), 2)
    project.output = rel
    storage.save(project)
    await progress("Done", 1.0)
    return rel
