"""Side-by-side page for keyframes and voices (the video comparison lives in compare.py).

    cd backend
    .venv\\Scripts\\python.exe -m app.compare_media <project_id> snapshot sdxl     # current keyframes + voice lines
    .venv\\Scripts\\python.exe -m app.compare_media <project_id> kokoro            # every line in its Kokoro voice
    .venv\\Scripts\\python.exe -m app.compare_media <project_id> page

Snapshot after each variant (e.g. keyframes with SDXL, then with Qwen-Image-Edit; voices with Qwen3-TTS) so the
columns sit next to each other. Output: projects/<id>/compare/media/<label>/…, media.json, compare/media.html
(http://<pc>:8000/files/<id>/compare/media.html).
"""
from __future__ import annotations

import argparse
import html
import json
import shutil
import sys

from . import config, storage
from .pipeline.common import all_shots, char_map


def _meta_path(pdir):
    return pdir / "compare" / "media.json"


def _load(pdir) -> dict:
    p = _meta_path(pdir)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"columns": []}


def _save(pdir, meta: dict) -> None:
    p = _meta_path(pdir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def snapshot(project_id: str, label: str) -> None:
    project = storage.load(project_id)
    pdir = storage.project_dir(project_id)
    base = pdir / "compare" / "media" / label
    col = {"label": label, "shots": {}}
    for sh in all_shots(project):
        entry: dict = {"qc": sh.qc_score, "notes": sh.qc_notes, "lines": []}
        if sh.keyframe and (pdir / sh.keyframe).is_file():
            dest = base / f"{sh.id}.png"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pdir / sh.keyframe, dest)
            entry["image"] = f"media/{label}/{sh.id}.png"
        for i, ln in enumerate(sh.dialogue):
            if ln.audio and (pdir / ln.audio).is_file():
                dest = base / f"{sh.id}_{i}.wav"
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(pdir / ln.audio, dest)
                entry["lines"].append(f"media/{label}/{sh.id}_{i}.wav")
        col["shots"][sh.id] = entry
    meta = _load(pdir)
    meta["columns"] = [c for c in meta["columns"] if c["label"] != label] + [col]
    _save(pdir, meta)
    page(project_id)


def kokoro(project_id: str) -> None:
    """Every line in the character's Kokoro voice (the old engine), as a column of its own."""
    from .pipeline.voice import _speed_for, synth
    project = storage.load(project_id)
    pdir = storage.project_dir(project_id)
    chars = char_map(project)
    col = {"label": "kokoro", "shots": {}}
    for sh in all_shots(project):
        lines = []
        for i, ln in enumerate(sh.dialogue):
            c = chars.get(ln.character_id)
            rel = f"media/kokoro/{sh.id}_{i}.wav"
            synth(ln.text, c.voice if c else config.NARRATOR_VOICE, _speed_for(ln.emotion), pdir / "compare" / rel)
            lines.append(rel)
        col["shots"][sh.id] = {"lines": lines}
    meta = _load(pdir)
    meta["columns"] = [c for c in meta["columns"] if c["label"] != "kokoro"] + [col]
    _save(pdir, meta)
    page(project_id)


def page(project_id: str) -> None:
    project = storage.load(project_id)
    pdir = storage.project_dir(project_id)
    meta = _load(pdir)
    cols = meta["columns"]
    chars = char_map(project)
    rows = []
    for sh in all_shots(project):
        said = "<br>".join(html.escape(f"{chars[ln.character_id].name if ln.character_id in chars else 'Narrator'}"
                                       f" ({ln.emotion}): {ln.text}") for ln in sh.dialogue)
        cells = []
        for c in cols:
            e = c["shots"].get(sh.id, {})
            img = (f'<a href="{e["image"]}"><img src="{e["image"]}" loading="lazy"></a>' if e.get("image") else "")
            qc = f'<div class="m">QC {e["qc"]}/10</div>' if e.get("qc") is not None else ""
            aud = "".join(f'<audio controls preload="none" src="{a}"></audio>' for a in e.get("lines", []))
            cells.append(f"<td>{img}{qc}{aud}</td>")
        rows.append(f'<tr><th>{sh.id}<div class="m">{html.escape(sh.visual[:140])}</div>'
                    f'<div class="d">{said}</div></th>{"".join(cells)}</tr>')
    head = "".join(f"<th>{html.escape(c['label'])}</th>" for c in cols)
    title = html.escape((project.story.title if project.story else project.id) + " · images + voices")
    doc = f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
body{{font:14px system-ui;background:#111;color:#eee;margin:12px}} table{{border-collapse:collapse}}
th,td{{border:1px solid #333;padding:6px;vertical-align:top;text-align:left}} th{{max-width:260px}}
img{{width:200px;border-radius:6px;display:block}} audio{{width:200px;display:block;margin-top:4px}}
.m{{color:#999;font-size:12px;font-weight:normal}} .d{{font-weight:normal;margin-top:6px}}
</style><h2>{title}</h2><table><tr><th>Shot</th>{head}</tr>{''.join(rows)}</table>"""
    (pdir / "compare" / "media.html").write_text(doc, encoding="utf-8")
    rel = (pdir / "compare" / "media.html").relative_to(config.PROJECTS_DIR).as_posix()
    print(f"page: http://192.168.0.212:{config.APP_PORT}/files/{rel}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project_id")
    ap.add_argument("action", choices=["snapshot", "kokoro", "page"])
    ap.add_argument("label", nargs="?")
    a = ap.parse_args()
    if a.action == "snapshot":
        if not a.label:
            sys.exit("snapshot needs a label, e.g. sdxl")
        snapshot(a.project_id, a.label)
    elif a.action == "kokoro":
        kokoro(a.project_id)
    else:
        page(a.project_id)


if __name__ == "__main__":
    main()
