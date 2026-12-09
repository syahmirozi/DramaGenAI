"""Server mode (vLLM / vLLM-Omni): settings and roles, LLM routing, runtime (startup choice, local engines),
server images and voices, server video models (/v1/videos multipart flow, parallel pool, H3 scene requests)."""
import io
import json
from pathlib import Path

import httpx
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from app import cloud_video, config, llm, ollama_client, openai_client, runtime, server_media, settings_store, storage
from app.pipeline import assemble, motion, scene_clips, sheets, visuals, voice
from app.settings_store import ServerUpdate, SettingsUpdate
from tests.test_scene_clips import ff, project_with_media

H3 = "FastVideo/FastH3-Omni-NVFP4-QAD"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(cloud_video, "POLL_S", 0)


def add_servers(*specs, mode="server") -> settings_store.Settings:
    """specs: (label, url, video_models, chat_models); also switches the app to `mode`."""
    return settings_store.update(SettingsUpdate(mode=mode, servers=[
        ServerUpdate(label=lb, base_url=u, video_models=v, chat_models=c) for lb, u, v, c in specs]))


def all_roles(server="spark"):
    return SettingsUpdate(roles={"script": {"server": server, "model": "chat"}, "vision": {"server": server, "model": "vl"},
                                 "image": {"server": server, "model": "img"}, "tts": {"server": server, "model": "tts"}})


def mock_http(monkeypatch, module, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def png_bytes(tmp_path) -> bytes:
    p = tmp_path / "out.png"
    assemble.run([ff(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x160", "-frames:v", "1", p])
    return p.read_bytes()


# ---------- settings, roles, routing ----------

def test_server_urls_ids_and_masked_keys():
    s = settings_store.update(SettingsUpdate(servers=[
        ServerUpdate(label="DGX Spark 1", base_url="192.168.0.201:8000", api_key="secret-key-9876"),
        ServerUpdate(label="DGX Spark 1", base_url="http://192.168.0.202:8000/v1/")]))
    assert [x.id for x in s.servers] == ["dgx_spark_1", "dgx_spark_1_2"]
    assert s.servers[0].base_url == "http://192.168.0.201:8000/v1"
    assert s.servers[1].base_url == "http://192.168.0.202:8000/v1"
    pub = settings_store.public(s).model_dump_json()
    assert "secret-key" not in pub and "…9876" in pub
    s = settings_store.update(SettingsUpdate(servers=[ServerUpdate(id="dgx_spark_1", label="A", base_url="h:1")]))
    assert s.servers[0].api_key == "secret-key-9876" and len(s.servers) == 1
    s = settings_store.update(SettingsUpdate(servers=[ServerUpdate(id="dgx_spark_1", label="A", base_url="h:1", api_key="")]))
    assert s.servers[0].api_key is None


def test_mode_decides_every_llm():
    add_servers(("Spark", "10.0.0.5:8000", [], ["chat", "vl"]), mode="local")
    s = settings_store.update(all_roles())
    assert isinstance(llm.script_llm(s), ollama_client.Ollama)  # local mode: roles are ignored
    s = settings_store.update(SettingsUpdate(mode="server"))
    w = llm.script_llm(s)
    assert isinstance(w, openai_client.OpenAIChat) and w.base_url == "http://10.0.0.5:8000/v1" and w.model == "chat"
    assert llm.vision_llm(s).model == "vl" and w._headers() == {}
    assert settings_store.describe_llm(s, "script") == {"provider": "Spark", "model": "chat"}
    assert settings_store.server_issues(s) == ["switch on a video model on a server"]
    s = settings_store.update(SettingsUpdate(roles={"vision": None}))
    with pytest.raises(llm.NotConfigured, match="keyframe check"):
        llm.vision_llm(s)
    s = settings_store.update(SettingsUpdate(servers=[]))  # removing the server drops its roles
    assert s.roles == {}


def test_roles_must_be_served_and_old_settings_migrate():
    settings_store.update(SettingsUpdate(servers=[ServerUpdate(label="S", base_url="h:1", models=["a"])]))
    with pytest.raises(ValueError, match="doesn't serve 'b'"):
        settings_store.update(SettingsUpdate(roles={"script": {"server": "s", "model": "b"}}))
    old = {"script_provider": "server", "script_server": "s", "script_model": "a", "qc_server": "s", "qc_model": "a",
           "servers": [{"id": "s", "label": "S", "base_url": "http://h:1/v1"}]}
    s = settings_store.Settings.model_validate(old)
    assert s.roles["script"].model == "a" and s.roles["vision"].server == "s" and s.mode == "local"


async def test_free_local_only_in_local_mode(monkeypatch):
    calls = []

    async def unload(self):
        calls.append(self.model)
    monkeypatch.setattr(ollama_client.Ollama, "unload", unload)
    await llm.free_local()
    assert calls == [config.SCRIPT_MODEL, config.VISION_MODEL]
    settings_store.update(SettingsUpdate(mode="server"))
    calls.clear()
    await llm.free_local()
    assert calls == []


async def test_ollama_unload_tolerates_a_stopped_engine(monkeypatch):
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


def test_server_test_endpoint_finds_chat_models_and_voices(monkeypatch):
    def handler(req):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": H3}, {"id": "Qwen/Qwen3-32B"}]})
        if req.url.path.endswith("/audio/voices"):
            return httpx.Response(200, json={"voices": ["vivian", {"name": "ryan"}]})
        body = json.loads(req.content)
        if body["model"] == H3:
            return httpx.Response(404, json={"error": {"message": "The model does not support Chat Completions API"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "H"}}]})
    mock_http(monkeypatch, openai_client, handler)  # one httpx module: covers server_media too
    add_servers(("Spark", "h:1", [], []))
    from app.main import app
    with TestClient(app) as c:
        r = c.post("/api/settings/servers/spark/test")
        assert r.status_code == 200, r.text
        assert r.json()["models"] == [{"id": H3, "chat": False, "url": "http://h:1/v1"},
                                      {"id": "Qwen/Qwen3-32B", "chat": True, "url": "http://h:1/v1"}]
        srv = settings_store.load().servers[0]
        assert srv.chat_models == ["Qwen/Qwen3-32B"] and srv.voices == ["vivian", "ryan"]
        assert c.post("/api/settings/servers/nope/test").status_code == 404


def test_one_server_with_several_urls_routes_each_model_to_its_port(monkeypatch):
    """vLLM serves one model per port: a Spark can be one entry with several URLs."""
    seen = []

    def handler(req):
        port = req.url.port
        seen.append((port, req.url.path))
        if req.url.path.endswith("/models"):
            ids = {8000: [H3], 8001: ["bosonai/higgs-tts-3-4b"], 8002: ["Qwen/Qwen3-32B"]}[port]
            return httpx.Response(200, json={"data": [{"id": i} for i in ids]})
        if req.url.path.endswith("/audio/voices"):
            return httpx.Response(200, json={"voices": ["en_woman"]} if port == 8001 else {})
        body = json.loads(req.content)
        if body["model"] != "Qwen/Qwen3-32B":
            return httpx.Response(404, json={"error": {"message": "not a chat model"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "H"}, "finish_reason": "stop"}]})
    mock_http(monkeypatch, openai_client, handler)
    settings_store.update(SettingsUpdate(mode="server", servers=[ServerUpdate(
        label="Spark", base_url="h:8000", extra_urls=["h:8001", " h:8002/v1 ", "h:8001"])]))
    srv = settings_store.load().servers[0]
    assert srv.extra_urls == ["http://h:8001/v1", "http://h:8002/v1"] and len(srv.urls) == 3
    from app.main import app
    with TestClient(app) as c:
        assert c.post("/api/settings/servers/spark/test").status_code == 200
    srv = settings_store.load().servers[0]
    assert srv.url_for("Qwen/Qwen3-32B") == "http://h:8002/v1" and srv.voices == ["en_woman"]
    assert srv.url_for("bosonai/higgs-tts-3-4b") == "http://h:8001/v1" and srv.url_for("other") == "http://h:8000/v1"
    assert llm.server_chat(srv, "Qwen/Qwen3-32B").base_url == "http://h:8002/v1"
    # saving the server again without extra_urls keeps them (and the model routes)
    settings_store.update(SettingsUpdate(servers=[ServerUpdate(id="spark", label="Spark", base_url="h:8000")]))
    assert settings_store.load().servers[0].url_for("Qwen/Qwen3-32B") == "http://h:8002/v1"


# ---------- runtime: startup choice + local engines ----------

async def test_runtime_server_mode_starts_nothing_and_lists_issues(monkeypatch):
    async def up(url, headers=None, timeout=3):
        return "h1" in url
    monkeypatch.setattr(runtime, "_up", up)
    add_servers(("Spark", "h1:8000", [H3], ["chat", "vl"]), mode="local")
    settings_store.update(SettingsUpdate(roles={"script": {"server": "spark", "model": "chat"}}))
    rt = runtime.Runtime()
    st = await rt.start("server")
    assert st.started and st.mode == "server" and all(e.state == "stopped" for e in st.engines)
    assert "choose a server model for images" in st.issues and st.servers == {"spark": True}
    assert settings_store.load().mode == "server"


async def test_runtime_local_mode_uses_running_engines_and_reports_missing(monkeypatch, tmp_path):
    async def up(url, headers=None, timeout=3):
        return config.OLLAMA_URL in url  # Ollama already running, ComfyUI not
    monkeypatch.setattr(runtime, "_up", up)
    settings_store.update(SettingsUpdate(local=settings_store.LocalEngines(
        ollama_exe=str(tmp_path / "nope.exe"), comfy_dir=str(tmp_path), comfy_python=str(tmp_path / "python.exe"))))
    rt = runtime.Runtime()
    st = await rt.start("local", ask_on_start=False)
    states = {e.name: e for e in st.engines}
    assert states["ollama"].state == "external" and states["comfyui"].state == "failed"
    assert "isn't installed" in states["comfyui"].error and st.issues and not settings_store.load().ask_on_start
    rt.stop_engines()  # never touches the external Ollama
    assert {e.name: e.state for e in rt.engines.values()} == {"ollama": "external", "comfyui": "stopped", "audio": "stopped"}


def test_runtime_routes(monkeypatch):
    started = []

    async def fake_start(mode, ask=None):
        started.append(mode)
        return runtime.RuntimeStatus(mode=mode, started=True)
    from app import main
    monkeypatch.setattr(main.runtime, "start", fake_start)
    with TestClient(main.app) as c:
        assert c.get("/api/runtime").status_code == 200
        assert c.post("/api/runtime/start", json={"mode": "server"}).json()["mode"] == "server"
        assert c.post("/api/runtime/shutdown").json() == {"ok": True}
    assert started == ["server"]


# ---------- server images + voices ----------

async def test_server_image_generation_and_edits(monkeypatch, tmp_path):
    png, seen = png_bytes(tmp_path), []

    def handler(req):
        seen.append((req.url.path, req.headers.get("content-type", ""), req.content))
        import base64
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png).decode()}]})
    mock_http(monkeypatch, server_media, handler)
    add_servers(("Spark", "h:1", [], []))
    settings_store.update(all_roles())
    await server_media.image("a plate", tmp_path / "a.png", seed=5, size="768x1344")
    ref = tmp_path / "ref.png"
    ref.write_bytes(png)
    await server_media.image("same person", tmp_path / "b.png", refs=[ref, ref])
    assert seen[0][0] == "/v1/images/generations" and json.loads(seen[0][2])["size"] == "768x1344"
    assert seen[1][0] == "/v1/images/edits" and "multipart" in seen[1][1]
    assert seen[1][2].count(b'name="image[]"') == 2 and (tmp_path / "b.png").read_bytes() == png


async def test_server_text_image_on_edit_models_uses_a_canvas(monkeypatch, tmp_path):
    """vLLM-Omni serves Qwen-Image-Edit on /images/edits only: text-only pictures go there on a blank canvas."""
    png, seen = png_bytes(tmp_path), []

    def handler(req):
        seen.append((req.url.path, req.content))
        if req.url.path.endswith("/generations"):
            return httpx.Response(404, json={"detail": "Not Found"})
        import base64
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png).decode()}]})
    mock_http(monkeypatch, server_media, handler)
    add_servers(("Spark", "h:1", [], []))
    up = all_roles()
    up.roles["image"] = settings_store.RoleRef(server="spark", model="Qwen/Qwen-Image-Edit-2511")
    settings_store.update(up)
    await server_media.image("a face", tmp_path / "a.png", size="1024x1024")
    assert [p for p, _ in seen] == ["/v1/images/edits"]
    assert b'filename="canvas.png"' in seen[0][1] and server_media.CANVAS_HINT.encode() in seen[0][1]
    # any other model whose server has no text-to-image route: same fallback after the 404
    settings_store.update(all_roles())
    seen.clear()
    await server_media.image("a plate", tmp_path / "b.png")
    assert [p for p, _ in seen] == ["/v1/images/generations", "/v1/images/edits"]
    assert (tmp_path / "b.png").read_bytes() == png


async def test_server_sheets_and_keyframes_use_reference_chains(monkeypatch, tmp_path):
    calls = []

    async def fake_image(prompt, dest, *, refs=None, size="", seed=None, negative="", s=None):
        calls.append((dest.name, prompt, [Path(r).name for r in refs or []], size))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(png_bytes(tmp_path))
        return dest
    monkeypatch.setattr(server_media, "image", fake_image)
    add_servers(("Spark", "h:1", [H3], []))
    settings_store.update(all_roles())
    p = project_with_media("srv_fasth3_omni_nvfp4_qad")
    c = p.story.characters[0]
    paths, seed = await sheets.render_sheet(p, c, sheets.look_of(c, None), comfy=None)
    assert [x[0].split("_")[2] for x in calls] == ["face", "front", "back"]
    assert calls[1][2] == [Path(paths["face"]).name] and calls[2][2] == [Path(paths["front"]).name]
    assert "Picture 1" in calls[1][1] and calls[0][3] == config.SERVER_SIZES["face"] and "sheet" in paths

    sc = p.story.scenes[0]
    sh = sc.shots[0]
    sh.characters, sh.visual = ["c1"], f"{c.name} looks out of the window"
    c.sheet = {"front": "characters/c1_front.png"}
    calls.clear()
    await visuals._render_keyframe(p, sh, sc, {x.id: x for x in p.story.characters}, comfy=None, refs={})
    name, prompt, refs, size = calls[0]
    assert refs == ["c1_front.png"] and "from Picture 1 looks out of the window" in prompt
    assert "Anime illustration" in prompt and size == config.SERVER_SIZES["keyframe"]


async def test_server_voices(monkeypatch, tmp_path):
    buf = io.BytesIO()
    sf.write(buf, np.zeros(24000, dtype="float32"), 24000, format="WAV")
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, content=buf.getvalue())
    mock_http(monkeypatch, server_media, handler)
    add_servers(("Spark", "h:1", [H3], []))
    s = settings_store.update(all_roles())
    s = settings_store.update(SettingsUpdate(voices=settings_store.Voices(female=["vivian", "serena"], male=["ryan"],
                                                                          narrator="aiden")))
    assert server_media.server_voice(config.VOICES["female"][1], "female", s) == "serena"
    assert server_media.server_voice(config.VOICES["female"][2], "female", s) == "vivian"
    assert server_media.server_voice("am_adam", "male", s) == "ryan"
    assert server_media.server_voice(config.NARRATOR_VOICE, None, s) == "aiden"
    p = project_with_media("srv_fasth3_omni_nvfp4_qad")
    await voice.generate_voices(p)
    p = storage.load(p.id)
    lines = [ln for sc in p.story.scenes for sh in sc.shots for ln in sh.dialogue]
    assert lines and all(ln.audio and ln.audio_s == 1.0 for ln in lines)
    assert bodies[0]["model"] == "tts" and bodies[0]["response_format"] == "wav" and bodies[0]["instructions"]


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


def test_base_h3_starts_on_the_keyframe_and_modes_follow_the_app_mode():
    add_servers(("Spark", "h:1", ["MiniMaxAI/MiniMax-H3"], []))
    m = cloud_video.models()["srv_minimax_h3"]
    assert m.image_field == "input_reference" and m.extra == {"size": "768x1344", "extra_params": {"task": "fl2va"}}
    assert cloud_video.models()["srv_minimax_h3_scene"].scene_adapter == "h3_ref"
    modes = motion.video_modes()
    assert modes["srv_minimax_h3"].available and not modes["ltx23"].available and modes["kenburns"].available
    settings_store.update(SettingsUpdate(mode="local"))
    modes = motion.video_modes()
    assert not modes["srv_minimax_h3"].available and modes["ltx23"].available


async def test_clips_refuse_a_model_from_the_other_mode():
    add_servers(("Spark", "h:1", [H3], []))
    p = project_with_media("ltx23", shots=2)
    with pytest.raises(ValueError, match="server mode"):
        await motion.generate_clips(p)


async def test_base_h3_scene_opens_on_the_first_keyframe():
    add_servers(("Spark", "h:1", ["MiniMaxAI/MiniMax-H3"], []))
    p = project_with_media("srv_minimax_h3_scene")
    sc = p.story.scenes[0]
    sc.shots[0].characters, sc.shots[0].visual = ["c1"], f"{p.story.characters[0].name} looks up"
    m = cloud_video.models()["srv_minimax_h3_scene"]
    assert m.extra["size"] == "768x1344"
    async with httpx.AsyncClient() as c:
        data, total = await scene_clips.build_request(c, "", m, p, sc, sc.shots, seed=3)
    assert isinstance(data["input_reference"], Path) and data["input_reference"].name == "k.png"
    assert "input_references" not in data and "Picture" not in data["prompt"]
    assert "Shot 1 (0-" in data["prompt"] and data["extra_params"] == {"task": "fl2va"} and data["seconds"] == str(total)


def test_stale_role_model_is_reported_and_doesnt_block_other_saves():
    settings_store.save(settings_store.Settings(
        mode="server", servers=[{"id": "s", "label": "S", "base_url": "http://h:1/v1", "models": ["new"]}],
        roles={"script": {"server": "s", "model": "old"}}))
    s = settings_store.update(SettingsUpdate(lan_access=False))  # unrelated save still works
    assert "S no longer serves 'old' (scripts + tags)" in settings_store.server_issues(s)
    with pytest.raises(ValueError, match="doesn't serve 'gone'"):
        settings_store.update(SettingsUpdate(roles={"image": {"server": "s", "model": "gone"}}))
