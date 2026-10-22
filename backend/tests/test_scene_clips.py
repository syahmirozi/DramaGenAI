"""Cloud scene mode: chunking, request building per adapter, mocked provider flow, assembly from scene clips."""
import json

import httpx
import pytest

from app import cloud_video, config, settings_store, storage
from app.pipeline import assemble, motion, scene_clips
from app.schemas import ProjectCreate
from tests.test_media import story


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.delenv("FAL_KEY", raising=False)
    monkeypatch.setattr(cloud_video, "POLL_S", 0)


def model(key):
    return cloud_video.models()[key]


def ff():
    try:
        return assemble.find_tool("ffmpeg")
    except FileNotFoundError:
        pytest.skip("ffmpeg not installed")


def project_with_media(mode="fal_kling3_scene", shots=4):
    p = storage.create(ProjectCreate(premise="x", style="anime", video_mode=mode))
    p.story = story(shots)
    pdir = storage.project_dir(p.id)
    (pdir / "keyframes").mkdir(parents=True)
    (pdir / "characters").mkdir()
    assemble.run([ff(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=384x672", "-frames:v", "1",
                  pdir / "keyframes" / "k.png"])
    for c in p.story.characters:
        for v in ("face", "front", "back"):
            assemble.run([ff(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x400", "-frames:v", "1",
                          pdir / "characters" / f"{c.id}_{v}.png"])
        c.sheet = {v: f"characters/{c.id}_{v}.png" for v in ("face", "front", "back")}
    for sc in p.story.scenes:
        for sh in sc.shots:
            sh.keyframe = "keyframes/k.png"
    storage.save(p)
    return p


def test_chunks_fit_the_model():
    s = story(6)
    for sc in s.scenes:
        for sh in sc.shots:
            sh.duration_s = 4.4
    m = model("fal_kling3_scene")
    groups = [g for sc in s.scenes for g in scene_clips.chunks(sc, m.max_scene_s)]
    assert all(sum(scene_clips.shot_seconds(x) for x in g) <= 15 for g in groups)
    durs, total = scene_clips.chunk_seconds(m, groups[0][:1])
    assert total >= 3 and sum(durs) == total


async def test_kling_request_uses_elements_and_multi_prompt(monkeypatch):
    p = project_with_media()
    sc = p.story.scenes[0]
    sh = sc.shots[0]
    sh.characters, sh.visual = ["c1", "c2"], f"{p.story.characters[0].name} glares at {p.story.characters[1].name}"
    sh.dialogue[0].character_id = "c1"

    async def ref(c, provider, key, path):
        return f"https://up/{path.name}"
    monkeypatch.setattr(cloud_video, "image_ref", ref)
    async with httpx.AsyncClient() as c:
        data, total = await scene_clips.build_request(c, "k", model("fal_kling3_scene"), p, sc, sc.shots)
    assert data["start_image_url"] == "https://up/k.png" and data["duration"] == str(total)
    assert len(data["elements"]) == 2
    assert data["elements"][0]["frontal_image_url"].endswith("c1_face.png")
    assert data["elements"][0]["reference_image_urls"] == ["https://up/c1_front.png", "https://up/c1_back.png"]
    first = data["multi_prompt"][0]["prompt"]
    assert "@Element1 glares at @Element2" in first and '@Element1 says' in first
    assert sum(int(x["duration"]) for x in data["multi_prompt"]) == total
    assert data["generate_audio"] is True


async def test_seedance_request_numbers_reference_images(monkeypatch):
    p = project_with_media("fal_seedance2_scene")
    sc = p.story.scenes[0]
    sc.shots[0].characters = ["c1"]

    async def ref(c, provider, key, path):
        return f"https://up/{path.name}"
    monkeypatch.setattr(cloud_video, "image_ref", ref)
    async with httpx.AsyncClient() as c:
        data, _ = await scene_clips.build_request(c, "k", model("fal_seedance2_scene"), p, sc, sc.shots)
    assert data["image_urls"][0] == "https://up/k.png" and len(data["image_urls"]) <= 9
    assert "opens on @Image1" in data["prompt"] and "Shot 1 (0-" in data["prompt"]
    assert data["aspect_ratio"] == "9:16"


async def test_generate_flow_assigns_windows(monkeypatch, tmp_path):
    p = project_with_media()
    settings_store.update(settings_store.SettingsUpdate(fal_api_key="k"))
    clip = tmp_path / "scene.mp4"
    assemble.run([ff(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=288x512:d=8", "-f", "lavfi",
                  "-i", "sine=f=300:d=8", "-shortest", "-c:v", "libx264", "-c:a", "aac", clip])
    bodies = []

    def handler(req: httpx.Request):
        if req.url.host == "rest.fal.ai":
            return httpx.Response(200, json={"upload_url": "https://storage.example/u", "file_url": "https://f/x.jpg"})
        if req.url.host == "storage.example":
            return httpx.Response(200)
        if req.url.host == "cdn.example":
            return httpx.Response(200, content=clip.read_bytes())
        if req.method == "POST":
            bodies.append(json.loads(req.content))
            return httpx.Response(200, json={"status_url": "https://queue.fal.run/s", "response_url": "https://queue.fal.run/r",
                                             "cancel_url": "https://queue.fal.run/c"})
        if req.url.path == "/s":
            return httpx.Response(200, json={"status": "COMPLETED"})
        return httpx.Response(200, json={"video": {"url": "https://cdn.example/v.mp4"}})

    real = httpx.AsyncClient
    monkeypatch.setattr(scene_clips.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    await motion.generate_clips(p)
    p = storage.load(p.id)
    shots = [sh for sc in p.story.scenes for sh in sc.shots]
    assert len(bodies) == len(p.story.scenes) and all("multi_prompt" in b for b in bodies)
    first_scene = p.story.scenes[0].shots
    assert first_scene[0].clip_offset_s == 0 and first_scene[1].clip_offset_s == first_scene[0].duration_s
    assert all(sh.clip and sh.clip_audio and sh.clip_model == "fal_kling3_scene" for sh in shots)

    rel = assemble._assemble_sync(p, lambda *_: None)   # cut windows + clip audio, subtitles still burned in
    out = storage.project_dir(p.id) / rel
    assert assemble.media_duration(out) == pytest.approx(sum(sh.duration_s for sh in shots), abs=0.2)


async def test_scene_budget_checked_before_requests(monkeypatch):
    p = project_with_media()
    settings_store.update(settings_store.SettingsUpdate(fal_api_key="k", cloud_budget_usd=0.5))
    with pytest.raises(ValueError, match="scene clips would cost"):
        await motion.generate_clips(p)


def test_spoken_shots_become_subtitle_only_events():
    s = story(2)
    shots = [sh for sc in s.scenes for sh in sc.shots]
    for sh in shots:
        sh.dialogue[0].audio, sh.dialogue[0].audio_s = "a.wav", 1.0
    ev = assemble.build_timeline(shots, frozenset({shots[0].id}))
    assert ev[0][2] is None and ev[0][3] == shots[0].dialogue[0].text
    assert ev[-1][2] == "a.wav"
