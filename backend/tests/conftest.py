import pytest
from pathlib import Path

from app import config
from app.ollama_client import LLMError
from app.pipeline import sheets


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path_factory, monkeypatch):
    """Keep metrics.jsonl, settings.json and other data/ writes out of the real data folder during tests
    (the real settings may switch on Qwen-Image-Edit, server mode, …)."""
    from app import settings_store
    data = tmp_path_factory.mktemp("data")
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", data / "settings.json")


class _NoTagLLM:
    model = "none"

    async def chat_json(self, *a, **kw):
        raise LLMError("tests never call a real LLM for tags")


@pytest.fixture(autouse=True)
def _no_real_tag_llm(monkeypatch):
    """Sheets ask the script LLM for tags; in tests that falls back to the descriptions."""
    monkeypatch.setattr(sheets, "tag_llm", lambda: _NoTagLLM())


@pytest.fixture(autouse=True)
def _no_real_installs(monkeypatch, request):
    """The startup check would clone nodes and download models: tests never install anything
    (test_provision.py exercises the installer against fakes)."""
    if request.module.__name__.endswith("test_provision"):
        return
    from app import provision

    async def no_install(self, s, kinds=None, keys=None):
        return self.status
    monkeypatch.setattr(provision.Provisioner, "install", no_install)
    monkeypatch.setattr(provision.Provisioner, "start", lambda self, s, keys=None, after=None, pending=False: None)


@pytest.fixture(autouse=True)
def _no_real_audio_engine(monkeypatch, request):
    """This PC has a real audio engine venv: runtime tests must not launch it."""
    if request.module.__name__.endswith("test_provision"):
        return
    from pathlib import Path
    from app import runtime
    monkeypatch.setattr(runtime, "audio_python", lambda: Path("Z:/no-audio-engine/python.exe"))


@pytest.fixture(autouse=True)
def _no_real_engines(monkeypatch):
    """The app may be running on this PC (ComfyUI :8188, Ollama, the audio engine): tests must never send it
    work. Point every engine URL at a closed port, so a test that forgets a fake fails fast instead."""
    from app import comfy_client, ollama_client, provision, runtime
    monkeypatch.setattr(provision, "_layout", None)  # no ComfyUI folders learned from a real ComfyUI
    from app import comfy_detect

    async def nothing_found():
        return []
    monkeypatch.setattr(comfy_detect, "detect", nothing_found)  # never adopt this PC's real ComfyUI
    comfy, ollama, audio = "http://127.0.0.1:9", "http://127.0.0.1:7", "http://127.0.0.1:13"  # closed ports
    monkeypatch.setattr(config, "COMFY_URL", comfy)
    monkeypatch.setenv("COMFY_URL", comfy)  # the ComfyUI URL setting (default :8188) never wins over this
    monkeypatch.setattr(config, "OLLAMA_URL", ollama)
    monkeypatch.setattr(comfy_client.Comfy.__init__, "__defaults__", (comfy, 1.5))
    monkeypatch.setattr(ollama_client.Ollama.__init__, "__defaults__",
                        (ollama, *ollama_client.Ollama.__init__.__defaults__[1:]))
    monkeypatch.setattr(runtime, "AUDIO_URL", audio)
    from app import audio_engine
    monkeypatch.setattr(audio_engine, "AUDIO_URL", audio)
    # and never launch the real engines (this PC has them installed)
    monkeypatch.setattr(runtime.Runtime, "_command", lambda self, name, s: (
        [f"Z:/no-engine/{name}.exe"], Path("Z:/no-engine"), {}))
