import pytest

from app import config
from app.ollama_client import LLMError
from app.pipeline import sheets


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path_factory, monkeypatch):
    """Keep metrics.jsonl and other data/ writes out of the real data folder during tests."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path_factory.mktemp("data"))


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
