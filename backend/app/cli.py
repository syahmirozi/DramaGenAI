"""Generate a script from the command line (no server needed).

    backend\\.venv\\Scripts\\python.exe -m app.cli "premise..." --genre revenge --style anime --seconds 60
(run from the backend folder)
"""
import argparse
import asyncio
import time

from . import storage
from .pipeline.script import generate_script
from .schemas import ProjectCreate


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("premise")
    ap.add_argument("--genre", default="romance")
    ap.add_argument("--style", default="realistic", choices=["realistic", "anime"])
    ap.add_argument("--seconds", type=int, default=60)
    a = ap.parse_args()

    project = storage.create(ProjectCreate(premise=a.premise, genre=a.genre, style=a.style,
                                           target_seconds=a.seconds))
    t0 = time.time()

    async def progress(msg, pct):
        print(f"[{time.time() - t0:5.0f}s {pct:4.0%}] {msg}", flush=True)

    project.story = await generate_script(project, progress=progress)
    storage.save(project)
    s = project.story
    print(f"\n{s.title} — {s.logline}\nproject {project.id}, {s.duration_s}s\n")
    for c in s.characters:
        print(f"  {c.id} {c.name} ({c.gender} {c.age}, {c.voice}): {c.appearance} | {c.wardrobe}")
    for sc in s.scenes:
        print(f"\n[{sc.id}] {sc.location}, {sc.time_of_day} — {sc.mood}")
        for sh in sc.shots:
            print(f"  {sh.id} {sh.duration_s:>4}s {sh.shot_type:<17} {sh.characters} {sh.visual}")
            print(f"       motion: {sh.motion}")
            for ln in sh.dialogue:
                print(f"       {ln.character_id} ({ln.emotion}): {ln.text}")


if __name__ == "__main__":
    asyncio.run(main())
