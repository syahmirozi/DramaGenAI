"""Render the same shots with several video models and build a side-by-side comparison page.

    cd backend
    .venv\\Scripts\\python.exe -m app.compare <project_id> --shots s01,s05,s08 --models wan5b,wan14b,ltx23

Output: projects/<id>/compare/<model>/<shot>.mp4, results.json and index.html
(open http://<pc>:8000/files/<id>/compare/index.html — works on a phone too).
Models run model-by-model so each is loaded once. Existing clips are skipped (re-run safe).
"""
from __future__ import annotations

import argparse
import asyncio
import html
import json
import logging
import time

from . import storage
from .comfy_client import Comfy
from .pipeline.common import all_shots
from .pipeline.motion import render_clip, video_modes

log = logging.getLogger("compare")


async def run(project_id: str, shot_ids: list[str], models: list[str], seed: int,
              seconds: float | None = None) -> None:
    project = storage.load(project_id)
    pdir = storage.project_dir(project_id)
    out = pdir / "compare"
    out.mkdir(exist_ok=True)
    results_path = out / "results.json"
    results = json.loads(results_path.read_text()) if results_path.exists() else {}
    shots = [s for s in all_shots(project) if s.id in shot_ids and s.keyframe]
    if seconds:  # same requested length for every model (each still caps at its own max)
        shots = [s.model_copy(update={"duration_s": seconds}) for s in shots]
    comfy = Comfy()
    modes = video_modes()
    for m in models:
        await comfy.free()  # unload the previous model family
        for shot in shots:
            rel = f"compare/{m}/{shot.id}.mp4"
            if (pdir / rel).exists() and results.get(m, {}).get(shot.id) or m not in modes or m == "kenburns":
                print(f"[skip] {m} {shot.id}")
                continue
            print(f"[{m}] {shot.id} ...", flush=True)
            t0 = time.time()
            try:
                info = await render_clip(project, shot, m, comfy, rel, seed=seed)
            except Exception as exc:  # keep going with the other models
                info = {"error": f"{type(exc).__name__}: {exc}"[:400], "seconds": round(time.time() - t0, 1)}
            print(f"[{m}] {shot.id} -> {info}", flush=True)
            results.setdefault(m, {})[shot.id] = info
            results_path.write_text(json.dumps(results, indent=2))
            write_page(project, shots, models, results, out)
    write_page(project, shots, models, results, out)


# Columns kept from earlier settings of a model (rendered once, never re-rendered)
ARCHIVED = {"ltx23_q3": "LTX-2.3 Q3 (single stage, before)"}


def label(m: str) -> str:
    modes = video_modes()
    return modes[m].label if m in modes else ARCHIVED.get(m, m)


def cell_info(r: dict) -> str:
    if "usd" in r:  # cloud model
        return f'{r["seconds"]:.0f}s render · {r["duration"]}s clip · ~${r["usd"]:.2f}'
    return f'{r["seconds"]:.0f}s render · {r["frames"]}f @ {r["fps"]}fps'


def write_page(project, shots, models, results, out) -> None:
    cols = "".join(f"<th>{html.escape(label(m))}</th>" for m in models)
    rows = []
    for s in shots:
        cells = [f'<td class="kf"><img src="../{s.keyframe}"><div>{s.id} · {html.escape(s.shot_type)}</div>'
                 f'<small>{html.escape(s.motion)}</small></td>']
        for m in models:
            r = results.get(m, {}).get(s.id)
            if not r:
                cells.append("<td class='pending'>pending…</td>")
            elif "error" in r:
                cells.append(f"<td class='err'>{html.escape(r['error'])}</td>")
            else:
                cells.append(f'<td><video src="{m}/{s.id}.mp4" poster="../{s.keyframe}" controls loop playsinline '
                             f'preload="none"></video>'
                             f'<div>{cell_info(r)}</div></td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    totals = "".join(
        f"<td>{sum(r.get('seconds', 0) for r in results.get(m, {}).values()):.0f}s total</td>" for m in models)
    page = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Video model comparison</title><style>
body{{background:#0f1115;color:#e6e8ee;font:14px system-ui;margin:0;padding:16px}}
h1{{font-size:20px}} .wrap{{overflow-x:auto}} table{{border-collapse:collapse}}
th,td{{border:1px solid #2a2f3a;padding:8px;vertical-align:top;text-align:center}}
td div{{color:#8b93a7;font-size:12px;margin-top:4px}} td small{{color:#8b93a7;display:block;max-width:220px}}
video,img{{width:220px;aspect-ratio:9/16;object-fit:cover;background:#000;border-radius:6px}}
.err{{color:#ef5350;max-width:220px}} .pending{{color:#8b93a7}}
</style></head><body>
<h1>{html.escape(project.story.title if project.story else project.id)} — video models</h1>
<p>Same keyframe, prompt and seed per row. Tap a clip to play (LTX-2.3 clips include generated sound).</p>
<div class="wrap"><table><tr><th>Keyframe</th>{cols}</tr>{''.join(rows)}
<tr><td>Render time</td>{totals}</tr></table></div></body></html>"""
    (out / "index.html").write_text(page, encoding="utf-8")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("project_id")
    ap.add_argument("--shots", required=True)
    ap.add_argument("--models", default="wan5b,wan14b,ltx23")
    ap.add_argument("--seed", type=int, default=12345)
    ap.add_argument("--seconds", type=float, default=None)
    a = ap.parse_args()
    asyncio.run(run(a.project_id, a.shots.split(","), a.models.split(","), a.seed, a.seconds))


if __name__ == "__main__":
    main()
