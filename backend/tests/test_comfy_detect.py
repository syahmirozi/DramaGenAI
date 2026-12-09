"""Finding ComfyUI on another PC: installs on disk (git, portable, Desktop) and running ones."""
import httpx
import pytest

from app import comfy_detect, config, provision, runtime, settings_store
from app.settings_store import SettingsUpdate


def make_install(base, python_rel):
    (base / "comfy").mkdir(parents=True)
    (base / "main.py").write_text("")
    py = base / python_rel
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("")
    return py


def test_finds_git_and_portable_installs(tmp_path, monkeypatch):
    git = tmp_path / "AI" / "ComfyUI"
    make_install(git, "venv/Scripts/python.exe")
    portable = tmp_path / "ComfyUI_windows_portable"
    (portable / "python_embeded").mkdir(parents=True)
    (portable / "python_embeded" / "python.exe").write_text("")
    (portable / "ComfyUI" / "comfy").mkdir(parents=True)
    (portable / "ComfyUI" / "main.py").write_text("")
    monkeypatch.setattr(comfy_detect, "_candidates", lambda: [
        (git, "git"), (portable, "git"), (tmp_path / "nothing", "git"), (git, "git")])
    found = comfy_detect.find_installs()
    assert [f.kind for f in found] == ["git", "portable"]
    assert found[0].python.endswith("venv\Scripts\python.exe") or found[0].python.endswith("venv/Scripts/python.exe")
    assert found[1].dir.endswith("ComfyUI") and "python_embeded" in found[1].python


async def test_startup_uses_a_found_comfyui_when_the_configured_one_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    other = tmp_path / "E" / "ComfyUI"
    py = make_install(other, ".venv/Scripts/python.exe")

    async def found():
        return [comfy_detect.ComfyFound(kind="git", dir=str(other), python=str(py))]
    monkeypatch.setattr(comfy_detect, "detect", found)
    s = settings_store.load()
    s = settings_store.update(SettingsUpdate(local=s.local.model_copy(update={
        "comfy_dir": str(tmp_path / "D" / "ComfyUI"), "comfy_python": str(tmp_path / "D" / "python.exe")})))
    s = await runtime.Runtime().find_comfy(s)
    assert s.local.comfy_dir == str(other) and settings_store.load().local.comfy_python == str(py)
    assert provision.comfy_problem(s) is None


async def test_a_running_comfyui_is_found_by_port(monkeypatch):
    real = httpx.AsyncClient

    def handler(req):
        if req.url.port == 8189:
            return httpx.Response(200, json={"system": {"comfyui_version": "0.41.0"}})
        return httpx.Response(404)
    monkeypatch.setattr(comfy_detect.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    assert [f.url for f in await comfy_detect.find_running()] == ["http://127.0.0.1:8189"]
