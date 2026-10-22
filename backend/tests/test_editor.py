"""Editor: timeline math, caption re-timing, API flow and a real ffmpeg render (cuts, transitions, slow-mo, freeze, text)."""
import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import config, editor, storage
from app.jobs import manager
from app.pipeline import assemble
from app.schemas import Edit, EditClip, EditText, ProjectCreate
from tests.test_media import story


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")


@pytest.fixture
def client(monkeypatch):
    # fresh queue per app instance; the lifespan context starts the job worker
    monkeypatch.setattr(manager, "_queue", asyncio.Queue())
    monkeypatch.setattr(manager, "jobs", {})
    from app.main import app
    with TestClient(app) as c:
        yield c


def ff():
    try:
        return assemble.find_tool("ffmpeg")
    except FileNotFoundError:
        pytest.skip("ffmpeg not installed")


def project_with_output(seconds=6.0):
    p = storage.create(ProjectCreate(premise="x", video_mode="kenburns"))
    p.story = story(3)
    shots = [sh for sc in p.story.scenes for sh in sc.shots]
    for sh in shots:
        sh.duration_s = seconds / len(shots)
    pdir = storage.project_dir(p.id)
    (pdir / "output").mkdir(parents=True)
    assemble.run([ff(), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=270x480:d={seconds}", "-f", "lavfi",
                  "-i", f"sine=f=330:d={seconds}", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                  pdir / "output" / "20261023_000000.clean.mp4"])
    (pdir / "output" / "20261023_000000.captions.json").write_text(json.dumps([[0.5, 1.5, "Hello"], [3.2, 4.0, "Run!"]]))
    p.output = "output/20261023_000000.mp4"
    storage.save(p)
    return p


def clip(cid, a, b, **kw):
    return EditClip(id=cid, src_in=a, src_out=b, **kw)


def test_layout_speed_freeze_and_overlaps():
    e = Edit(source="output/x.mp4", clips=[clip("a", 0, 2), clip("b", 2, 3, speed=0.5, freeze_s=1),
                                            clip("c", 3, 4, transition="white_flash", transition_s=0.6)])
    lay = editor.layout(e)
    assert [round(x[2], 2) for x in lay] == [2.0, 3.0, 1.0]       # 1 s at half speed + 1 s freeze
    assert lay[2][3] == 0.5                                        # transition capped at half the shorter clip
    assert editor.total_length(e) == pytest.approx(2 + 3 + 1 - 0.5)
    assert editor.atempo(0.25) == "atempo=0.5000,atempo=0.5000" and editor.atempo(1.0) == "anull"


def test_captions_follow_cuts_and_speed():
    e = Edit(source="output/x.mp4", clips=[clip("a", 3, 4.2, speed=0.5), clip("b", 0, 2)])
    caps = editor.map_captions([(0.5, 1.5, "Hello"), (3.2, 4.0, "Run!")], e)
    assert caps[0] == (pytest.approx(0.4), pytest.approx(2.0), "Run!")     # slowed 2x, first on the timeline
    assert caps[1][2] == "Hello" and caps[1][0] == pytest.approx(2.4 + 0.5)


def test_default_edit_is_one_clip_per_shot():
    p = project_with_output()
    e = editor.default_edit(p)
    assert e.source.endswith(".clean.mp4") and len(e.clips) == 3
    assert e.clips[0].label == p.story.scenes[0].shots[0].id and e.clips[-1].src_out == pytest.approx(6.0, abs=0.1)


def test_render_with_transitions_slowmo_freeze_and_text():
    p = project_with_output()
    p.edit = Edit(source="output/20261023_000000.clean.mp4", clips=[
        clip("a", 0, 2, filter="warm"),
        clip("b", 3, 4.5, speed=0.5, transition="white_flash", transition_s=0.5),
        clip("c", 4.5, 6, transition="crossfade", freeze_s=1.0, filter="faded"),
    ], texts=[EditText(id="t1", text="EP 1", start=0, end=1.5, style="title", position="top"),
              EditText(id="t2", text="Rafaela", start=0.2, end=1.8, style="name", position="lower_third")])
    storage.save(p)
    rel, info = editor.render_sync(p, lambda *_: None)
    out = storage.project_dir(p.id) / rel
    assert out.is_file() and rel.startswith("output/edit_")
    assert assemble.media_duration(out) == pytest.approx(editor.total_length(p.edit), abs=0.25)
    caps = json.loads((out.parent / (out.stem + ".captions.json")).read_text())
    assert [c[2] for c in caps] == ["Hello", "Run!"]


def test_edit_api_save_validate_render(client):
    p = project_with_output()
    v = client.get(f"/api/projects/{p.id}/edit").json()
    assert v["saved"] is False and len(v["edit"]["clips"]) == 3 and v["captions"]
    bad = dict(v["edit"], clips=[dict(v["edit"]["clips"][0], src_out=99)])
    assert client.put(f"/api/projects/{p.id}/edit", json=bad).status_code == 400
    e = dict(v["edit"], clips=v["edit"]["clips"][::-1])   # reorder
    saved = client.put(f"/api/projects/{p.id}/edit", json=e).json()
    assert saved["saved"] and saved["edit"]["clips"][0]["id"] == v["edit"]["clips"][-1]["id"]
    job = client.post(f"/api/projects/{p.id}/edit/render").json()
    t0 = time.time()
    while time.time() - t0 < 60:
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["status"] not in ("queued", "running"):
            break
        time.sleep(0.1)
    assert j["status"] == "done", j.get("error")
    p = storage.load(p.id)
    assert p.edit.output and p.publish.source == p.edit.output
    assert client.delete(f"/api/projects/{p.id}/edit").json()["saved"] is False
