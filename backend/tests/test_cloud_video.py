"""Cloud video providers (fal.ai / Replicate) against a mocked HTTP transport: request shape, polling,
download, key masking, budget cap."""
import json

import httpx
import pytest

from app import cloud_video, config, settings_store, storage
from app.pipeline import assemble, motion
from app.schemas import CloudVideoModel, ProjectCreate
from tests.test_media import story


@pytest.fixture(autouse=True)
def tmp_env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.delenv("FAL_KEY", raising=False)
    monkeypatch.delenv("REPLICATE_API_TOKEN", raising=False)
    monkeypatch.setattr(cloud_video, "POLL_S", 0)


def mock_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(cloud_video.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def keyframe(tmp_path):
    png = tmp_path / "kf.png"
    assemble.run([assemble.find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x160",
                  "-frames:v", "1", png])
    return png


def test_duration_and_input_mapping():
    veo = next(m for m in cloud_video.CATALOG if m.key == "fal_veo31fast")
    assert cloud_video.pick_duration(veo, 4.6) == 6 and cloud_video.pick_duration(veo, 30) == 8
    d = cloud_video.build_input(veo, "data:x", "walks", "blur", 6, 123)
    assert d["duration"] == "6s" and d["image_url"] == "data:x" and d["negative_prompt"] == "blur"
    assert d["aspect_ratio"] == "9:16" and d["seed"] == 123
    kling = next(m for m in cloud_video.CATALOG if m.key == "fal_kling3")
    d = cloud_video.build_input(kling, "data:x", "walks", "", 5, None)
    assert d["start_image_url"] == "data:x" and d["duration"] == "5" and "negative_prompt" not in d


def test_find_video_url_shapes():
    assert cloud_video.find_video_url({"video": {"url": "https://a/v.mp4"}}) == "https://a/v.mp4"
    assert cloud_video.find_video_url(["https://b/v.mp4"]) == "https://b/v.mp4"
    assert cloud_video.find_video_url({"videos": [{"url": "https://c/v.mp4"}]}) == "https://c/v.mp4"
    assert cloud_video.find_video_url({"nothing": 1}) is None


def test_keys_are_masked_and_custom_models_listed():
    custom = CloudVideoModel(key="rep_seedance1", label="Seedance 1 Pro (Replicate)", provider="replicate",
                             endpoint="bytedance/seedance-1-pro", image_field="image", durations=[5, 10],
                             duration_fmt="int", usd_per_s=0.15)
    s = settings_store.update(settings_store.SettingsUpdate(fal_api_key=" fal-secret-1234 ", custom_video_models=[custom]))
    pub = settings_store.public(s).model_dump_json()
    assert "fal-secret" not in pub and "…1234" in pub
    modes = motion.video_modes()
    assert modes["fal_kling3"].available and not modes["rep_seedance1"].available
    assert ProjectCreate(premise="x", video_mode="rep_seedance1").video_mode == "rep_seedance1"
    with pytest.raises(ValueError):
        ProjectCreate(premise="x", video_mode="no_such_model")


async def test_fal_queue_flow(monkeypatch, tmp_path):
    settings_store.update(settings_store.SettingsUpdate(fal_api_key="fal-key"))
    seen, polls = [], iter(["IN_QUEUE", "IN_PROGRESS", "COMPLETED"])

    def handler(req: httpx.Request):
        seen.append((req.method, str(req.url)))
        if req.url.host in ("cdn.fal.media", "storage.example"):  # the key never goes to file hosts
            assert "Authorization" not in req.headers
            return httpx.Response(200, content=b"MP4DATA")
        assert req.headers["Authorization"] == "Key fal-key"
        if req.url.host == "rest.fal.ai":  # keyframe upload
            assert req.url.params["storage_type"] == "gcs" and json.loads(req.content)["content_type"] == "image/jpeg"
            return httpx.Response(200, json={"upload_url": "https://storage.example/put/1",
                                             "file_url": "https://v3.fal.media/files/kf.jpg"})
        if req.method == "POST":
            body = json.loads(req.content)
            assert body["image_url"] == "https://v3.fal.media/files/kf.jpg" and body["duration"] == "6"
            return httpx.Response(200, json={"request_id": "r1", "status_url": "https://queue.fal.run/x/requests/r1/status",
                                             "response_url": "https://queue.fal.run/x/requests/r1",
                                             "cancel_url": "https://queue.fal.run/x/requests/r1/cancel"})
        if req.url.path.endswith("/status"):
            return httpx.Response(200, json={"status": next(polls)})
        if req.url.path.endswith("/requests/r1"):
            return httpx.Response(200, json={"video": {"url": "https://cdn.fal.media/out.mp4"}})
        return httpx.Response(200, content=b"MP4DATA")

    mock_http(monkeypatch, handler)
    m = next(m for m in cloud_video.CATALOG if m.key == "fal_hailuo02")
    dest = tmp_path / "clips" / "s01.mp4"
    info = await cloud_video.render(m, keyframe(tmp_path), "she turns", "blur", 4.2, dest, seed=7)
    assert dest.read_bytes() == b"MP4DATA"
    assert info["duration"] == 6 and info["usd"] == pytest.approx(0.27) and info["provider"] == "fal"
    assert ("PUT", "https://storage.example/put/1") in seen
    assert ("POST", "https://queue.fal.run/fal-ai/minimax/hailuo-02/standard/image-to-video") in seen


async def test_replicate_failure_is_readable(monkeypatch, tmp_path):
    custom = CloudVideoModel(key="rep_x", label="Rep X", provider="replicate", endpoint="o/m",
                             image_field="image", durations=[5], duration_fmt="int")
    settings_store.update(settings_store.SettingsUpdate(replicate_api_token="r8_tok", custom_video_models=[custom]))

    def handler(req: httpx.Request):
        assert req.headers["Authorization"] == "Bearer r8_tok"
        if req.method == "POST":
            assert json.loads(req.content)["input"]["duration"] == 5
            return httpx.Response(201, json={"status": "starting", "urls": {"get": "https://api.replicate.com/v1/predictions/p1",
                                                                          "cancel": "https://api.replicate.com/v1/predictions/p1/cancel"}})
        return httpx.Response(200, json={"status": "failed", "error": "NSFW content detected"})

    mock_http(monkeypatch, handler)
    with pytest.raises(cloud_video.CloudError, match="NSFW"):
        await cloud_video.render(custom, keyframe(tmp_path), "p", "", 3, tmp_path / "o.mp4")


async def test_budget_and_missing_key_stop_before_any_request(monkeypatch, tmp_path):
    p = storage.create(ProjectCreate(premise="x", video_mode="fal_seedance2"))
    p.story = story(4)
    for sh in [s for sc in p.story.scenes for s in sc.shots]:
        sh.keyframe = "keyframes/k.png"
    mock_http(monkeypatch, lambda r: pytest.fail("no request expected"))
    with pytest.raises(ValueError, match="needs a fal.ai API key"):
        await motion.generate_clips(p)
    settings_store.update(settings_store.SettingsUpdate(fal_api_key="k", cloud_budget_usd=1.0))
    with pytest.raises(ValueError, match="per-job budget"):
        await motion.generate_clips(p)
