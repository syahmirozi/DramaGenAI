"""Claude + server mode: Claude Code writes and checks; images, voices and video run on the servers.
And the list of what the servers still need (vLLM can't load models over HTTP: the app shows commands)."""
import httpx
import pytest

from app import claude_client, config, llm, openai_client, runtime, server_media, server_needs, settings_store, storage
from app.pipeline import motion, sound
from app.settings_store import ServerUpdate, SettingsUpdate

H3 = "FastVideo/FastH3-Omni-NVFP4-QAD"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(claude_client, "find_exe", lambda path=None: path or "claude.exe")


def spark(models=(H3,), chat=(), video=(H3,)):
    s = settings_store.update(SettingsUpdate(mode="claude_server", servers=[ServerUpdate(
        label="Spark", base_url="h:8000", models=list(models), chat_models=list(chat), video_models=list(video))]))
    return s


def test_claude_writes_and_the_server_renders():
    s = spark()
    assert isinstance(llm.script_llm(s), claude_client.ClaudeCli)
    assert isinstance(llm.vision_llm(s), claude_client.ClaudeCli)
    assert settings_store.on_server(s.mode) and not settings_store.on_pc(s.mode) and settings_store.ref_images(s)
    modes = motion.video_modes(s)
    assert modes["srv_fasth3_omni_nvfp4_qad"].available and not modes["ltx23"].available
    # only images and voices are required from the servers (Claude does scripts + keyframe check)
    assert settings_store.server_issues(s) == ["choose a server model for images", "choose a server model for voices"]


def test_needs_list_picks_and_missing_models():
    s = spark(models=(H3, "Qwen/Qwen-Image-Edit-2511", "Qwen/Qwen3-32B"), chat=("Qwen/Qwen3-32B",))
    by = {n.role: n for n in server_needs.needs(s)}
    assert set(by) == {"image", "tts", "voice", "music", "video"}   # no script/vision in Claude + server
    assert by["image"].state == "pick" and by["image"].candidates == ["Spark · Qwen/Qwen-Image-Edit-2511"]
    assert by["tts"].state == "missing" and any("higgs" in x.model for x in by["tts"].suggestions)
    assert "vllm" in by["tts"].suggestions[0].command
    assert by["voice"].required is False and by["video"].state == "ok"
    assert by["music"].required is False and by["music"].state == "missing"
    assert "acestep.api_server" in by["music"].suggestions[0].command
    s = settings_store.update(SettingsUpdate(roles={"image": {"server": "spark", "model": "Qwen/Qwen-Image-Edit-2511"}}))
    assert {n.role: n.state for n in server_needs.needs(s)}["image"] == "ok"
    s = settings_store.update(SettingsUpdate(mode="server"))
    by = {n.role: n for n in server_needs.needs(s)}
    assert by["script"].state == "pick" and by["vision"].state == "missing"
    assert server_needs.needs(settings_store.update(SettingsUpdate(mode="claude"))) == []


async def test_runtime_claude_server_starts_nothing_and_checks_the_cli(monkeypatch):
    spark()
    checked = []

    async def status(exe=None):
        checked.append(1)
        return {"found": True, "logged_in": True, "error": None}

    async def up(url, headers=None, timeout=3):
        return True
    monkeypatch.setattr(claude_client, "status", status)
    monkeypatch.setattr(runtime, "_up", up)
    rt = runtime.Runtime()
    st = await rt.start("claude_server")
    assert checked and all(e.state == "stopped" for e in st.engines) and st.claude["logged_in"]
    assert "choose a server model for images" in st.issues


ACE = "acestep-v15-turbo"


def ace_handler(log: list, flac: bytes, polls: int = 2):
    """ACE-Step's API server: release_task -> query_result (queued, then done) -> /v1/audio."""
    import json as _json
    state = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        log.append((req.method, req.url.path))
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"code": 200, "data": {"models": [{"name": ACE, "is_default": True}]}})
        if req.url.path == "/release_task":
            log.append(_json.loads(req.content))
            return httpx.Response(200, json={"code": 200, "error": None, "data": {"task_id": "t1", "status": "queued"}})
        if req.url.path == "/query_result":
            state["n"] += 1
            done = state["n"] >= polls
            res = _json.dumps([{"file": "/v1/audio?path=%2Ftmp%2Fa.flac", "status": 1}]) if done else "[]"
            return httpx.Response(200, json={"code": 200, "data": [{"task_id": "t1", "status": 1 if done else 0,
                                                                     "result": res}]})
        if req.url.path == "/v1/audio":
            assert req.url.params["path"] == "/tmp/a.flac"
            return httpx.Response(200, content=flac)
        return httpx.Response(404, json={"detail": "not found"})
    return handler


def mock_http(monkeypatch, module, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


async def test_ace_step_lists_its_model_and_is_a_music_candidate(monkeypatch):
    mock_http(monkeypatch, openai_client, ace_handler([], b""))
    assert await openai_client.OpenAIChat(None, "", "http://spark2:8005/v1").list_models() == [ACE]
    s = spark(models=(H3, ACE))
    by = {n.role: n for n in server_needs.needs(s)}
    assert by["music"].state == "pick" and by["music"].candidates == [f"Spark \u00b7 {ACE}"]
    assert by["image"].candidates == [] and by["tts"].candidates == []


async def test_server_music_scores_the_episode(monkeypatch, tmp_path):
    from tests.test_scene_clips import project_with_media
    s = spark(models=(H3, ACE))
    assert not sound.wants("music", s) and not sound.wants("foley", s)        # no music role picked yet
    s = settings_store.update(SettingsUpdate(roles={"music": {"server": "spark", "model": ACE}}))
    assert sound.wants("music", s) and not sound.wants("foley", s)            # Foley stays on this PC
    log: list = []
    mock_http(monkeypatch, server_media, ace_handler(log, b"fLaC-bytes"))
    monkeypatch.setattr(server_media, "MUSIC_POLL_S", 0)
    p = project_with_media()
    rel = await sound.generate_music(p)
    assert rel and rel.startswith(sound.AUTO_PREFIX) and storage.load(p.id).music == rel
    assert (storage.project_dir(p.id) / rel).read_bytes() == b"fLaC-bytes"
    body = next(x for x in log if isinstance(x, dict))
    assert body["model"] == ACE and body["lyrics"] == "[Instrumental]" and body["audio_format"] == "flac"
    assert body["use_random_seed"] is False and 10 <= body["audio_duration"] <= 240
    assert [x for x in log if isinstance(x, tuple)].count(("POST", "/query_result")) == 2


async def test_server_music_failure_names_the_server(monkeypatch):
    spark(models=(H3, ACE))
    settings_store.update(SettingsUpdate(roles={"music": {"server": "spark", "model": ACE}}))

    def handler(req):
        if req.url.path == "/release_task":
            return httpx.Response(200, json={"data": {"task_id": "t1"}})
        return httpx.Response(200, json={"data": [{"task_id": "t1", "status": 2, "result": "out of memory"}]})
    mock_http(monkeypatch, server_media, handler)
    with pytest.raises(server_media.ServerMediaError, match="Spark .*out of memory"):
        await server_media.music("score", 20, 1, config.PROJECTS_DIR / "x.flac")
