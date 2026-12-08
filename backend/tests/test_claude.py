"""Claude mode: Claude Code CLI for text + the keyframe check, ComfyUI + Kokoro on this PC (no Ollama)."""
import json
import subprocess

import pytest
from pydantic import BaseModel

from app import claude_client, config, llm, runtime, settings_store
from app.ollama_client import LLMError
from app.pipeline import motion, script
from app.settings_store import SettingsUpdate


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(claude_client, "find_exe", lambda path=None: path or "claude.exe")


class Answer(BaseModel):
    title: str
    n: int


def fake_cli(monkeypatch, result: dict, calls: list, code: int = 0, extra: str = ""):
    """Replace the subprocess: record (cmd, stdin) and print stream-json events ending in `result`."""
    def run(cmd, stdin, timeout):
        calls.append((cmd, json.loads(stdin)))
        out = json.dumps({"type": "system", "subtype": "init"}) + "\n" + extra
        if result is not None:
            out += json.dumps({"type": "result", **result}) + "\n"
        return subprocess.CompletedProcess(cmd, code, out.encode(), b"boom")
    monkeypatch.setattr(claude_client, "_run", run)


def test_turn_folds_retries_and_keeps_images():
    system, turn = claude_client.to_turn([
        {"role": "system", "content": "Be a writer."},
        {"role": "user", "content": "Write it.", "images": ["/9j/abc", "iVBORw0"]},
        {"role": "assistant", "content": '{"title": "x"}'},
        {"role": "user", "content": "Fix: n is missing"}])
    assert system == "Be a writer."
    content = turn["message"]["content"]
    assert [c["source"]["media_type"] for c in content[:2]] == ["image/jpeg", "image/png"]
    text = content[2]["text"]
    assert text.index("Write it.") < text.index('{"title": "x"}') < text.index("Fix: n is missing")
    assert "Your previous answer" in text
    _, single = claude_client.to_turn([{"role": "user", "content": "Hi"}])
    assert single["message"]["content"] == [{"type": "text", "text": "Hi"}]


async def test_chat_json_uses_structured_output_and_isolated_cli(monkeypatch):
    calls = []
    fake_cli(monkeypatch, {"is_error": False, "structured_output": {"title": "Revenge", "n": 3},
                           "total_cost_usd": 0.01}, calls)
    c = claude_client.ClaudeCli("opus", effort="high")
    got, raw = await c.chat_json([{"role": "system", "content": "sys"}, {"role": "user", "content": "go"}],
                                 Answer, temperature=0.8, keep_alive="5m", num_ctx=4096)
    assert got == Answer(title="Revenge", n=3) and json.loads(raw) == {"title": "Revenge", "n": 3}
    cmd, stdin = calls[0]
    assert cmd[cmd.index("--tools") + 1] == "" and cmd[cmd.index("--setting-sources") + 1] == ""
    assert "--no-session-persistence" in cmd and cmd[cmd.index("--model") + 1] == "opus"
    assert cmd[cmd.index("--effort") + 1] == "high" and cmd[cmd.index("--system-prompt") + 1] == "sys"
    assert json.loads(cmd[cmd.index("--json-schema") + 1])["required"] == ["title", "n"]
    assert stdin["type"] == "user" and c.cost_usd == pytest.approx(0.01)


async def test_chat_json_errors_are_readable(monkeypatch):
    c = claude_client.ClaudeCli()
    fake_cli(monkeypatch, {"is_error": True, "result": "usage limit reached"}, [])
    with pytest.raises(RuntimeError, match="usage limit"):
        await c.chat_json([{"role": "user", "content": "x"}], Answer)
    fake_cli(monkeypatch, None, [], code=1)
    with pytest.raises(RuntimeError, match="code 1: boom"):
        await c.chat_json([{"role": "user", "content": "x"}], Answer)
    fake_cli(monkeypatch, {"is_error": False, "result": '{"title": "t"}'}, [])  # no structured output, bad JSON
    with pytest.raises(LLMError):
        await c.chat_json([{"role": "user", "content": "x"}], Answer)


async def test_script_retry_loop_works_with_claude(monkeypatch):
    calls = []
    answers = iter([{"title": "a", "n": 0}, {"title": "a", "n": 2}])

    def run(cmd, stdin, timeout):
        calls.append(json.loads(stdin))
        ev = {"type": "result", "is_error": False, "structured_output": next(answers)}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(ev).encode(), b"")
    monkeypatch.setattr(claude_client, "_run", run)

    async def quiet(*a):
        pass
    got = await script._ask(claude_client.ClaudeCli(), "Write", Answer,
                            lambda a: [] if a.n else ["n must be > 0"], "test", quiet, 0)
    assert got.n == 2 and "n must be > 0" in calls[1]["message"]["content"][-1]["text"]
    assert script.llm_name(claude_client.ClaudeCli("sonnet")) == "claude:sonnet"


def test_claude_mode_routes_both_llms_and_keeps_media_on_this_pc():
    s = settings_store.update(SettingsUpdate(mode="claude", claude=settings_store.ClaudeCode(
        exe=' "C:\\x\\claude.exe" ', model="opus", vision_model=" ", effort="high")))
    assert s.claude.exe == "C:\\x\\claude.exe" and s.claude.vision_model == "sonnet"
    w, v = llm.script_llm(s), llm.vision_llm(s)
    assert isinstance(w, claude_client.ClaudeCli) and (w.model, w.effort) == ("opus", "high")
    assert isinstance(v, claude_client.ClaudeCli) and v.model == "sonnet"
    assert settings_store.describe_llm(s, "qc") == {"provider": "claude", "model": "sonnet"}
    modes = motion.video_modes(s)
    assert modes["wan5b"].available and modes["ltx23"].available
    assert settings_store.public(s).claude.model == "opus"


async def test_free_local_skips_ollama_in_claude_mode(monkeypatch):
    unloaded = []

    async def unload(self):
        unloaded.append(self.model)
    monkeypatch.setattr(llm.Ollama, "unload", unload)
    await llm.free_local(settings_store.update(SettingsUpdate(mode="claude")))
    assert unloaded == []


async def test_runtime_claude_mode_starts_only_comfyui_and_checks_the_cli(monkeypatch):
    async def up(url, headers=None, timeout=3):
        return config.COMFY_URL in url  # ComfyUI already running

    async def status(exe=None):
        return {"found": True, "logged_in": False, "error": "not logged in: run `claude` once and sign in (/login)"}
    monkeypatch.setattr(runtime, "_up", up)
    monkeypatch.setattr(claude_client, "status", status)
    rt = runtime.Runtime()
    st = await rt.start("claude")
    states = {e.name: e.state for e in st.engines}
    assert states == {"ollama": "stopped", "comfyui": "external", "audio": "stopped"}  # audio: not installed
    assert st.mode == "claude" and st.claude["logged_in"] is False
    assert st.issues == ["Claude Code: not logged in: run `claude` once and sign in (/login)"]


async def test_hung_wmi_is_reported_instead_of_a_silent_comfyui_hang(monkeypatch, tmp_path):
    """Python 3.13 asks WMI for the CPU type when torch loads; a hung WMI hung ComfyUI with no log output."""
    py = tmp_path / "python.exe"
    py.write_text("")
    monkeypatch.setattr(runtime.Runtime, "_command", lambda self, name, s: ([str(py)], tmp_path, {}))

    async def down(url, headers=None, timeout=3):
        return False

    async def hung(python, timeout=20):
        return False
    monkeypatch.setattr(runtime, "_up", down)
    monkeypatch.setattr(runtime, "_wmi_ok", hung)
    rt = runtime.Runtime()
    await rt._start_engine("comfyui", settings_store.load())
    assert rt.engines["comfyui"].state == "failed" and "restart_wmi.ps1" in rt.engines["comfyui"].error
    assert "comfyui" not in rt.procs
