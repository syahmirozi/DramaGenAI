"""Publish page: checks, metadata validation, real ffmpeg publish render, SRT, package, cleanup."""
import asyncio
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import config, metrics, publish, storage
from app.deps import jobs
from app.pipeline import assemble
from app.schemas import ProjectCreate, SeriesCreate
from tests.test_media import story


@pytest.fixture(autouse=True)
def tmp_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "projects").mkdir()


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app)


def ffmpeg():
    try:
        return assemble.find_tool("ffmpeg")
    except FileNotFoundError:
        pytest.skip("ffmpeg not installed")


def make_image(path, size="270x480"):
    path.parent.mkdir(parents=True, exist_ok=True)
    assemble.run([ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}", "-frames:v", "1", path])


def make_video(path, seconds=3.0, audio=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    args = [ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s=270x480:r=24:d={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=f=440:d={seconds}", "-c:a", "aac"]
    assemble.run(args + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", path])


def probe(path):
    out = assemble.run([assemble.find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of", "csv=p=0", path])
    return tuple(int(x) for x in out.strip().split(","))


def project_with_media(series_id=None, number=None, video=True):
    p = storage.create(ProjectCreate(premise="x", target_seconds=15, video_mode="kenburns"),
                       series_id=series_id, episode_number=number)
    p.story = story(2)
    pdir = storage.project_dir(p.id)
    shots = [s for sc in p.story.scenes for s in sc.shots]
    for i, sh in enumerate(shots):
        make_image(pdir / f"keyframes/s{i}.png")
        sh.keyframe, sh.duration_s, sh.qc_score = f"keyframes/s{i}.png", 1.5, 8
        sh.dialogue[0].audio, sh.dialogue[0].audio_s = f"audio/s{i}_0.wav", 1.0
        (pdir / "audio").mkdir(exist_ok=True)
        (pdir / sh.dialogue[0].audio).write_bytes(b"RIFF")
    if video:
        make_video(pdir / "output/20260101_000000.mp4", 3.0)
        p.output = "output/20260101_000000.mp4"
    storage.save(p)
    return storage.load(p.id)


def series_with_cover():
    s = storage.create_series(SeriesCreate(premise="x"))
    s.title, s.logline, s.synopsis = "Moon Bride", "l", "syn"
    make_image(storage.series_dir(s.id) / "covers/123.png", "540x960")
    s.cover = "covers/123.png"
    storage.save_series(s)
    return s


# ---------- checks / views ----------

def test_checks_and_views(client):
    p = project_with_media()
    c = {x["key"]: x for x in publish.checks(p)}
    assert c["script"]["status"] == "ok" and c["keyframes"]["status"] == "ok" and c["output"]["status"] == "ok"
    assert c["clips"]["status"] == "ok"  # kenburns
    assert c["length"]["status"] == "warn"  # 3 s vs 15 s target
    assert c["publish"]["status"] == "warn" and c["thumbnail"]["status"] == "warn"
    assert c["fresh"]["status"] == "ok" and c["voices"]["status"] == "ok"

    p.story.scenes[0].shots[0].qc_score = 3
    p.story.scenes[0].shots[0].keyframe = None
    p.video_mode = "ltx23"
    c = {x["key"]: x for x in publish.checks(p)}
    assert c["qc"]["status"] == "warn" and c["keyframes"]["status"] == "fail" and c["clips"]["status"] == "warn"

    v = client.get(f"/api/publish/projects/{p.id}").json()
    assert v["project"]["id"] == p.id and v["outputs"][0]["duration_s"] == pytest.approx(3.0, abs=0.1)
    assert v["thumbnails"] == ["keyframes/s0.png", "keyframes/s1.png"] and v["finals"] == []

    empty = storage.create(ProjectCreate(premise="y"))
    assert {x["key"]: x["status"] for x in publish.checks(empty)} == {"script": "fail", "output": "fail"}


def test_publish_series_view(client):
    s = series_with_cover()
    ep = project_with_media(s.id, 1, video=False)
    v = client.get(f"/api/publish/series/{s.id}").json()
    assert v["series"]["title"] == "Moon Bride" and v["series"]["episodes"][0]["id"] == ep.id
    assert v["episodes"][0]["thumbnails"][0] == "../../covers/123.png" and v["packages"] == []


# ---------- metadata ----------

def test_save_publish_validates_paths(client, tmp_path):
    s = series_with_cover()
    ep = project_with_media(s.id, 1)
    url = f"/api/projects/{ep.id}/publish"
    base = ep.publish.model_dump()
    r = client.put(url, json={**base, "title": "Ep 1", "hashtags": [" #drama ", ""], "thumbnail": "cover",
                              "source": "output/20260101_000000.mp4", "trim_start": 0.5})
    assert r.status_code == 200, r.text
    m = r.json()["publish"]
    assert m["thumbnail"] == "../../covers/123.png" and m["hashtags"] == ["#drama"] and m["trim_start"] == 0.5
    assert storage.load(ep.id).publish.title == "Ep 1"

    (tmp_path / "outside.mp4").write_bytes(b"x")
    for bad in ({"source": "../../../../outside.mp4"}, {"source": "keyframes/s0.png"},
                {"thumbnail": "../../series.json"}, {"thumbnail": "../../../outside.png"},
                {"final": "output/20260101_000000.mp4"}, {"trim_start": 2.0, "trim_end": 1.0}):
        assert client.put(url, json={**base, **bad}).status_code == 400, bad
    alone = project_with_media(video=False)
    assert client.put(f"/api/projects/{alone.id}/publish",
                      json={**base, "thumbnail": "cover"}).status_code == 400
    assert client.post(f"/api/projects/{alone.id}/publish/render").status_code == 400

    job = jobs.submit(ep.id, "clips", lambda progress: None)  # no worker in tests: stays queued
    try:
        assert client.put(url, json=base).status_code == 409
    finally:
        asyncio.run(jobs.cancel(job.id))


# ---------- render ----------

def test_publish_render_episode_with_cards():
    s = series_with_cover()
    ep = project_with_media(s.id, 1)
    ep.publish.trim_start, ep.publish.trim_end = 0.3, 0.2
    ep.publish.outro_text = "To be continued… {x}"
    storage.save(ep)
    rel = asyncio.run(publish.render_publish(ep.id))
    out = storage.project_dir(ep.id) / rel
    assert rel.startswith("publish/") and out.exists()
    assert assemble.media_duration(out) == pytest.approx(1.5 + 2.5 + 2.0, abs=0.2)
    assert probe(out) == (1080, 1920) and publish.has_audio(out)
    assert storage.load(ep.id).publish.final == rel
    step = [r for r in metrics.read() if r.get("stage") == "publish"][-1]
    assert step["ok"] and step["intro"] and step["outro"] and step["model"] == "ffmpeg"


def test_publish_render_plain_without_audio():
    p = project_with_media(video=False)
    make_video(storage.project_dir(p.id) / "output/a.mp4", 2.0, audio=False)
    p.output = "output/a.mp4"
    p.publish.intro_card = p.publish.outro_card = False
    storage.save(p)
    rel, info = publish._render_sync(storage.load(p.id), lambda *_: None)
    out = storage.project_dir(p.id) / rel
    assert assemble.media_duration(out) == pytest.approx(2.0, abs=0.15) and publish.has_audio(out)
    assert info == {"duration_s": 2.0, "intro": False, "outro": False, "source": "output/a.mp4"}


# ---------- SRT ----------

def test_srt_offsets(client):
    p = project_with_media()
    # timeline: s0 line 0.25-1.25, s1 line 1.75-2.75 (shots are 1.5 s)
    raw = publish.srt_events(p, raw=True)
    assert [(round(a, 2), round(b, 2)) for a, b, _ in raw] == [(0.25, 1.25), (1.75, 2.75)]
    p.publish.trim_start, p.publish.trim_end = 0.5, 0.5     # keeps 0.5-2.5 of the 3 s output
    ev = publish.srt_events(p)                              # + 1.5 s intro (first keyframe exists)
    assert [(round(a, 2), round(b, 2)) for a, b, _ in ev] == [(1.5, 2.25), (2.75, 3.5)]
    p.publish.intro_card = False
    p.publish.trim_start = 1.3                              # first line cut entirely
    ev = publish.srt_events(p)
    assert [(round(a, 2), round(b, 2)) for a, b, _ in ev] == [(0.45, 1.2)]
    storage.save(p)
    r = client.get(f"/api/projects/{p.id}/subtitles.srt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "attachment" in r.headers["content-disposition"] and ".srt" in r.headers["content-disposition"]
    assert r.text.startswith("1\n00:00:00,450 --> 00:00:01,200\n")
    assert publish.srt_time(3723.4567) == "01:02:03,457"


# ---------- package ----------

def test_package_zip(client):
    s = series_with_cover()
    assert client.post(f"/api/publish/series/{s.id}/package").status_code == 400  # no episodes with video
    ep1 = project_with_media(s.id, 1)
    ep1.publish.title, ep1.publish.caption, ep1.publish.hashtags = "The Wedding", "cap", ["#a"]
    storage.save(ep1)
    project_with_media(s.id, 2, video=False)
    rel = asyncio.run(publish.build_package(s.id))
    z = zipfile.ZipFile(storage.series_dir(s.id) / rel)
    assert z.testzip() is None and all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())
    assert sorted(z.namelist()) == ["EP01 - The Wedding.mp4", "EP01.srt", "cover.png", "metadata.json"]
    meta = json.loads(z.read("metadata.json"))
    assert meta["series"]["title"] == "Moon Bride" and len(meta["episodes"]) == 2
    e1, e2 = meta["episodes"]
    assert e1["caption"] == "cap" and e1["hashtags"] == ["#a"] and e1["duration_s"] == pytest.approx(3.0, abs=0.1)
    assert e2["file"] is None
    assert b"00:00:00,250" in z.read("EP01.srt")  # raw output timeline (no publish render)
    assert rel.startswith("package/moon-bride_")
    assert client.get(f"/api/publish/series/{s.id}").json()["packages"][0]["path"] == rel


# ---------- cleanup ----------

def test_cleanup_project_move_restore_empty(client):
    p = project_with_media()
    pdir = storage.project_dir(p.id)
    for rel in ("keyframes/old_1.png", "render/seg.mp4", "compare/wan5b/s01.mp4", "output/old.mp4", "music/bgm.mp3"):
        (pdir / rel).parent.mkdir(parents=True, exist_ok=True)
        (pdir / rel).write_bytes(b"x" * 10)
    pj = (pdir / "project.json").read_bytes()

    rep = client.get(f"/api/cleanup/project/{p.id}").json()
    files = {f["path"]: f["referenced"] for g in rep["groups"] for f in g["files"]}
    assert {g["category"] for g in rep["groups"]} == {"audio", "compare", "keyframes", "output", "render"}
    assert files["keyframes/s0.png"] and not files["keyframes/old_1.png"] and not files["render/seg.mp4"]
    assert files["compare/wan5b/s01.mp4"] and files[p.output] and not files["output/old.mp4"]
    assert rep["unused_bytes"] == 30 and rep["trash_bytes"] == 0

    assert client.post(f"/api/cleanup/project/{p.id}", json={}).status_code == 400
    rep = client.post(f"/api/cleanup/project/{p.id}",
                      json={"categories": ["keyframes", "render", "compare"],
                            "paths": ["keyframes/s0.png", "../project.json", "project.json"]}).json()
    assert rep["moved"] == 2 and rep["trash_bytes"] == 20
    assert (pdir / "keyframes/s0.png").exists() and not (pdir / "keyframes/old_1.png").exists()
    assert (pdir / "compare/wan5b/s01.mp4").exists() and (pdir / "music/bgm.mp3").exists()
    assert (pdir / "project.json").read_bytes() == pj

    # compare/ only goes when listed explicitly
    rep = client.post(f"/api/cleanup/project/{p.id}", json={"paths": ["compare/wan5b/s01.mp4"]}).json()
    assert rep["moved"] == 1 and not (pdir / "compare/wan5b/s01.mp4").exists()

    (pdir / "render").mkdir(exist_ok=True)
    (pdir / "render/seg.mp4").write_bytes(b"new")  # conflict: never overwritten
    rep = client.post(f"/api/cleanup/project/{p.id}/trash/restore").json()
    assert rep["restored"] == 2 and rep["conflicts"] == 1
    assert (pdir / "keyframes/old_1.png").exists() and (pdir / "compare/wan5b/s01.mp4").exists()
    assert (pdir / "render/seg.mp4").read_bytes() == b"new" and rep["trash_bytes"] == 10

    rep = client.delete(f"/api/cleanup/project/{p.id}/trash").json()
    assert rep["trash_bytes"] == 0 and not (pdir / ".trash").exists()
    assert (pdir / "project.json").read_bytes() == pj
    assert client.get("/api/cleanup/project/zzzzzzzzzz").status_code == 404
    assert client.get(f"/api/cleanup/bogus/{p.id}").status_code == 422


def test_cleanup_series_folders_only(client):
    s = series_with_cover()
    sdir = storage.series_dir(s.id)
    (sdir / "covers/456.png").write_bytes(b"x" * 5)
    (sdir / "characters").mkdir()
    (sdir / "characters/c1_1.png").write_bytes(b"x" * 7)
    ep = project_with_media(s.id, 1, video=False)
    ep.publish.thumbnail = "../../covers/456.png"   # an episode thumbnail keeps that cover referenced
    storage.save(ep)
    rep = client.get(f"/api/cleanup/series/{s.id}").json()
    files = {f["path"]: f["referenced"] for g in rep["groups"] for f in g["files"]}
    assert set(files) == {"covers/123.png", "covers/456.png", "characters/c1_1.png"}
    assert files["covers/123.png"] and files["covers/456.png"] and not files["characters/c1_1.png"]
    rep = client.post(f"/api/cleanup/series/{s.id}", json={"categories": ["characters", "covers", "episodes"]}).json()
    assert rep["moved"] == 1 and (sdir / "series.json").exists()
    assert (storage.project_dir(ep.id) / "project.json").exists() and (sdir / ".trash").exists()
