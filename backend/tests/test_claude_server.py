"""Claude + server mode: Claude Code writes and checks; images, voices and video run on the servers.
And the list of what the servers still need (vLLM can't load models over HTTP: the app shows commands)."""
import pytest

from app import claude_client, config, llm, runtime, server_needs, settings_store
from app.pipeline import motion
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
    assert set(by) == {"image", "tts", "voice", "video"}            # no script/vision in Claude + server
    assert by["image"].state == "pick" and by["image"].candidates == ["Spark · Qwen/Qwen-Image-Edit-2511"]
    assert by["tts"].state == "missing" and any("higgs" in x.model for x in by["tts"].suggestions)
    assert "vllm" in by["tts"].suggestions[0].command
    assert by["voice"].required is False and by["video"].state == "ok"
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
