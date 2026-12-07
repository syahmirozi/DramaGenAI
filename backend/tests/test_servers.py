"""Inference servers (vLLM / vLLM-Omni): settings, LLM routing, local Ollama only when used,
server video models (/v1/videos multipart flow, parallel pool, H3 scene requests)."""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import cloud_video, config, llm, ollama_client, ollama_service, openai_client, settings_store, storage
from app.pipeline import assemble, motion, scene_clips
from app.settings_store import ServerUpdate, SettingsUpdate
from tests.test_scene_clips import ff, project_with_media

H3 = "FastVideo/FastH3-Omni-NVFP4-QAD"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(cloud_video, "POLL_S", 0)
    monkeypatch.setattr(ollama_service, "state", lambda: None)  # no Windows service in tests


def add_servers(*specs) -> settings_store.Settings:
    """specs: (label, url, video_models, chat_models)"""
    return settings_store.update(SettingsUpdate(servers=[
        ServerUpdate(label=lb, base_url=u, video_models=v, chat_models=c) for lb, u, v, c in specs]))


def mock_http(monkeypatch, module, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


# ---------- settings + LLM routing ----------

def test_server_urls_ids_and_masked_keys():
    s = settings_store.update(SettingsUpdate(servers=[
        ServerUpdate(label="DGX Spark 1", base_url="192.168.0.201:8000", api_key="secret-key-9876"),
        ServerUpdate(label="DGX Spark 1", base_url="http://192.168.0.202:8000/v1/")]))
    assert [x.id for x in s.servers] == ["dgx_spark_1", "dgx_spark_1_2"]
    assert s.servers[0].base_url == "http://192.168.0.201:8000/v1"
    assert s.servers[1].base_url == "http://192.168.0.202:8000/v1"
    pub = settings_store.public(s).model_dump_json()
    assert "secret-key" not in pub and "…9876" in pub
    # resaving without a key keeps it; "" clears it
    s = settings_store.update(SettingsUpdate(servers=[ServerUpdate(id="dgx_spark_1", label="A", base_url="h:1")]))
    assert s.servers[0].api_key == "secret-key-9876" and len(s.servers) == 1
    s = settings_store.update(SettingsUpdate(servers=[ServerUpdate(id="dgx_spark_1", label="A", base_url="h:1", api_key="")]))
    assert s.servers[0].api_key is None


def test_script_and_qc_on_a_server(monkeypatch):
    add_servers(("Spark", "10.0.0.5:8000", [], ["Qwen/Qwen3-32B", "Qwen/Qwen2.5-VL-72B"]))
    with pytest.raises(ValueError, match="its model for scripts"):
        settings_store.update(SettingsUpdate(script_provider="server", script_server="spark"))
    settings_store.update(SettingsUpdate(servers=[ServerUpdate(id="spark", label="Spark", base_url="10.0.0.5:8000",
                                                               models=["Qwen/Qwen3-32B", "Qwen/Qwen2.5-VL-72B"])]))
    with pytest.raises(ValueError, match="doesn't serve 'gpt-x'"):
        settings_store.update(SettingsUpdate(script_provider="server", script_server="spark", script_model="gpt-x"))
    s = settings_store.update(SettingsUpdate(script_provider="server", script_server="spark", script_model="Qwen/Qwen3-32B",
                                             qc_provider="server", qc_server="spark", qc_model="Qwen/Qwen2.5-VL-72B"))
    w = llm.script_llm(s)
    assert isinstance(w, openai_client.OpenAIChat) and w.base_url == "http://10.0.0.5:8000/v1"
    assert w.model == "Qwen/Qwen3-32B" and w.name == "Spark" and w._headers() == {}
    assert llm.vision_llm(s).model == "Qwen/Qwen2.5-VL-72B"
    assert not llm.ollama_needed(s)
    assert settings_store.describe_llm(s, "script") == {"provider": "Spark", "model": "Qwen/Qwen3-32B"}
    # removing the server falls back to local Ollama
    s = settings_store.update(SettingsUpdate(servers=[]))
    assert s.script_provider == "ollama" and s.qc_provider == "ollama" and llm.ollama_needed(s)
    assert isinstance(llm.script_llm(s), ollama_client.Ollama)


async def test_local_ollama_untouched_when_unused(monkeypatch):
    calls = []

    async def unload(self):
        calls.append(self.model)
    monkeypatch.setattr(ollama_client.Ollama, "unload", unload)
    await llm.free_local()
    assert calls == [config.SCRIPT_MODEL, config.VISION_MODEL]
    add_servers(("Spark", "h:1", [], ["m", "vl"]))
    settings_store.update(SettingsUpdate(script_provider="server", script_server="spark", script_model="m",
                                         qc_provider="server", qc_server="spark", qc_model="vl"))
    calls.clear()
    await llm.free_local()
    assert calls == []


async def test_ollama_unload_tolerates_a_stopped_service(monkeypatch):
    def down(req):
        raise httpx.ConnectError("refused")
    mock_http(monkeypatch, ollama_client, down)
    await ollama_client.Ollama().unload()  # no exception


async def test_vision_messages_become_image_parts(monkeypatch):
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        assert "authorization" not in req.headers
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
            {"score": 8, "people_count": 1, "problems": [], "panels": 1, "off_model": []})}}]})
    mock_http(monkeypatch, openai_client, handler)
    from app.pipeline.visuals import QCResult
    vl = openai_client.OpenAIChat(None, "vl", "http://h:1/v1", name="Spark")
    r, _ = await vl.chat_json([{"role": "user", "content": "check", "images": ["/9j/AAAA", "iVBORw0K"]}], QCResult,
                              keep_alive="5m", num_ctx=4096)
    parts = seen["messages"][0]["content"]
    assert [p["type"] for p in parts] == ["image_url", "image_url", "text"]
    assert parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,") and r.score == 8


async def test_unreachable_server_is_a_readable_error(monkeypatch):
    def down(req):
        raise httpx.ConnectError("refused")
    mock_http(monkeypatch, openai_client, down)
    from app.schemas import OutlineDraft
    with pytest.raises(RuntimeError, match="Spark unreachable"):
        await openai_client.OpenAIChat(None, "m", "http://h:1/v1", name="Spark").chat_json(
            [{"role": "user", "content": "x"}], OutlineDraft)


def test_server_test_endpoint_finds_chat_models(monkeypatch):
    def handler(req):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": H3}, {"id": "Qwen/Qwen3-32B"}]})
        body = json.loads(req.content)
        if body["model"] == H3:
            return httpx.Response(404, json={"error": {"message": "The model does not support Chat Completions API"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "H"}}]})
    mock_http(monkeypatch, openai_client, handler)
    add_servers(("Spark", "h:1", [], []))
    from app.main import app
    with TestClient(app) as c:
        r = c.post("/api/settings/servers/spark/test")
        assert r.status_code == 200, r.text
        assert r.json()["models"] == [{"id": H3, "chat": False}, {"id": "Qwen/Qwen3-32B", "chat": True}]
        assert settings_store.load().servers[0].chat_models == ["Qwen/Qwen3-32B"]
        assert c.post("/api/settings/servers/nope/test").status_code == 404


def test_switching_to_server_stops_ollama(monkeypatch):
    applied = []
    monkeypatch.setattr(ollama_service, "apply",
                        lambda s=None: applied.append(llm.ollama_needed(s or settings_store.load())) or {})
    add_servers(("Spark", "h:1", [], ["m", "vl"]))
    from app.main import app
    with TestClient(app) as c:
        applied.clear()  # startup check
        assert c.put("/api/settings", json={"script_provider": "server", "script_server": "spark",
                                            "script_model": "m"}).status_code == 200
        assert applied == []  # QC still local: Ollama stays
        assert c.put("/api/settings", json={"qc_provider": "server", "qc_server": "spark",
                                            "qc_model": "vl"}).status_code == 200
        assert applied == [False]
        assert c.put("/api/settings", json={"script_provider": "ollama"}).status_code == 200
        assert applied == [False, True]
        assert c.put("/api/settings", json={"script_provider": "server"}).status_code == 200  # model kept
        assert c.put("/api/settings", json={"qc_provider": "server", "qc_server": "gone"}).status_code == 400


def test_service_commands(monkeypatch):
    cmds, st = [], {"v": "running"}
    monkeypatch.setattr(ollama_service, "state", lambda: st["v"])
    monkeypatch.setattr(ollama_service, "_sc", lambda *a: cmds.append(a) or (0, ""))
    s = settings_store.Settings(script_provider="server", qc_provider="server")
    ollama_service.apply(s)
    assert cmds == [("stop", "DramaGen-Ollama"), ("config", "DramaGen-Ollama", "start=", "demand")]
    cmds.clear()
    st["v"] = "stopped"
    out = ollama_service.apply(settings_store.Settings())
    assert cmds == [("config", "DramaGen-Ollama", "start=", "auto"), ("start", "DramaGen-Ollama")]
    assert out["needed"] and out["error"] is None
    monkeypatch.setattr(ollama_service, "_sc", lambda *a: (5, "Access is denied."))
    out = ollama_service.apply(settings_store.Settings())
    assert "set_ollama_service.ps1 -Mode Auto" in out["error"]


# ---------- video on servers ----------

def test_server_video_modes_pool_same_model():
    add_servers(("Spark 1", "h1:8000", [H3], []), ("Spark 2", "h2:8000", [H3, "Wan-AI/Wan2.2-I2V-A14B-Diffusers"], []))
    ms = cloud_video.models()
    h3, scene, wan = ms["srv_fasth3_omni_nvfp4_qad"], ms["srv_fasth3_omni_nvfp4_qad_scene"], ms["srv_wan2_2_i2v_a14b_diffusers"]
    assert h3.servers == ["spark_1", "spark_2"] and h3.provider == "server" and h3.audio
    assert scene.scene_adapter == "h3_ref" and min(scene.durations) == 4 and max(scene.durations) == 15
    assert wan.servers == ["spark_2"] and wan.image_field == "input_reference"
    modes = motion.video_modes()
    assert modes[h3.key].kind == "server" and modes[h3.key].servers == ["Spark 1", "Spark 2"] and modes[scene.key].scene
    assert cloud_video.estimate_usd(h3, 5) == 0


def test_server_form_uploads_images_and_json():
    m = cloud_video.models(add_servers(("S", "h:1", [H3], [])))["srv_fasth3_omni_nvfp4_qad"]
    img = Path(__file__)  # any file: jpeg_bytes is only called for Paths, patched below
    data = cloud_video.build_input(m, img, "walks", "", 5, 7)
    assert data["seconds"] == "5" and data["seed"] == 7 and data["prompt"].startswith("Same people")
    import unittest.mock as um
    with um.patch.object(cloud_video, "jpeg_bytes", lambda p: b"JPG"):
        form, files = cloud_video.server_form(m, data)
    assert form["model"] == H3 and form["size"] == "768x1344"
    assert json.loads(form["extra_params"]) == {"task": "ref2va"}
    assert files == [("input_references", (img.stem + ".jpg", b"JPG", "image/jpeg"))]


def server_handler(clip: Path, log: list, fail_first: bool = False):
    state = {"polls": 0}

    def handler(req: httpx.Request):
        host = req.url.host
        if req.method == "POST" and req.url.path == "/v1/videos":
            body = req.content.decode("latin-1")
            log.append((host, body))
            return httpx.Response(200, json={"id": f"vid_{host}_{len(log)}", "status": "queued"})
        if req.method == "GET" and req.url.path.endswith("/content"):
            return httpx.Response(200, content=clip.read_bytes())
        if req.method == "GET":
            state["polls"] += 1
            if fail_first and state["polls"] == 1:
                return httpx.Response(200, json={"status": "failed", "error": {"code": 400, "message": "bad size"}})
            return httpx.Response(200, json={"status": "completed" if state["polls"] % 2 == 0 else "in_progress"})
        return httpx.Response(404)
    return handler


def sample_clip(tmp_path, seconds=5):
    clip = tmp_path / "c.mp4"
    assemble.run([ff(), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=288x512:d={seconds}", "-f", "lavfi",
                  "-i", f"sine=f=300:d={seconds}", "-shortest", "-c:v", "libx264", "-c:a", "aac", clip])
    return clip


async def test_per_shot_clips_spread_over_two_servers(monkeypatch, tmp_path):
    add_servers(("Spark 1", "s1:8000", [H3], []), ("Spark 2", "s2:8000", [H3], []))
    p = project_with_media("srv_fasth3_omni_nvfp4_qad", shots=4)
    log = []
    mock_http(monkeypatch, cloud_video, server_handler(sample_clip(tmp_path), log))
    await motion.generate_clips(p)
    p = storage.load(p.id)
    shots = [sh for sc in p.story.scenes for sh in sc.shots]
    assert all(sh.clip and sh.clip_model == "srv_fasth3_omni_nvfp4_qad" for sh in shots)
    assert {h for h, _ in log} == {"s1", "s2"} and len(log) == len(shots)
    body = log[0][1]
    assert 'name="extra_params"' in body and '"task": "ref2va"' in body and 'name="input_references"' in body
    assert 'name="seconds"' in body and "768x1344" in body and "Anime style" in body


async def test_server_failure_message_names_the_server(monkeypatch, tmp_path):
    add_servers(("Spark 1", "s1:8000", [H3], []))
    p = project_with_media("srv_fasth3_omni_nvfp4_qad", shots=2)
    mock_http(monkeypatch, cloud_video, server_handler(sample_clip(tmp_path), [], fail_first=True))
    with pytest.raises(cloud_video.CloudError, match="on Spark 1 failed: bad size"):
        await motion.generate_clips(p)


async def test_h3_scene_request_uses_pictures(monkeypatch, tmp_path):
    add_servers(("Spark 1", "s1:8000", [H3], []))
    p = project_with_media("srv_fasth3_omni_nvfp4_qad_scene")
    sc = p.story.scenes[0]
    sh = sc.shots[0]
    sh.characters, sh.visual = ["c1"], f"{p.story.characters[0].name} looks up"
    sh.dialogue[0].character_id = "c1"
    m = cloud_video.models()["srv_fasth3_omni_nvfp4_qad_scene"]
    async with httpx.AsyncClient() as c:
        data, total = await scene_clips.build_request(c, "", m, p, sc, sc.shots, seed=5)
    imgs = data["input_references"]
    assert all(isinstance(x, Path) for x in imgs) and imgs[0].name == "k.png" and len(imgs) <= 9
    assert "opens on Picture 1" in data["prompt"] and "from Picture 2 looks up" in data["prompt"]
    assert "from Picture 2 says" in data["prompt"] and data["seconds"] == str(total) and data["seed"] == 5

    log = []
    mock_http(monkeypatch, scene_clips, server_handler(sample_clip(tmp_path, 8), log))
    await motion.generate_clips(p)
    p = storage.load(p.id)
    assert all(s.clip_audio for s in p.story.scenes[0].shots) and len(log) == len(p.story.scenes)
