import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import openai_client, settings_store
from app.ollama_client import Ollama
from app.pipeline import script
from app.schemas import OutlineDraft
from tests.test_script import OUTLINE


@pytest.fixture(autouse=True)
def tmp_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def mock_openai(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(openai_client.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_saved_openai_key_is_kept_but_never_returned():
    """The script writer follows the app's mode now; an old saved OpenAI key stays in settings.json."""
    settings_store.save(settings_store.Settings(openai_api_key="sk-secret-abcd1234"))
    from app.main import app
    with TestClient(app) as c:
        assert "sk-secret" not in c.get("/api/settings").text
        assert c.put("/api/settings", json={"lan_access": False}).status_code == 200
    assert settings_store.load().openai_api_key == "sk-secret-abcd1234"


def test_script_llm_follows_the_mode():
    assert isinstance(script.script_llm(), Ollama)
    settings_store.save(settings_store.Settings(
        mode="server", servers=[{"id": "s", "label": "S", "base_url": "http://h:1/v1"}],
        roles={"script": {"server": "s", "model": "qwen"}}))
    llm = script.script_llm()
    assert isinstance(llm, openai_client.OpenAIChat) and llm.model == "qwen" and llm.base_url == "http://h:1/v1"


async def test_chat_json_structured_output_and_temperature_fallback(monkeypatch):
    calls = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        calls.append(body)
        assert request.headers["authorization"] == "Bearer sk-x"
        if "temperature" in body:
            return httpx.Response(400, json={"error": {"message": "Unsupported value: 'temperature'"}})
        assert body["response_format"]["type"] == "json_schema"
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                                                      "message": {"content": json.dumps(OUTLINE)}}]})

    mock_openai(monkeypatch, handler)
    llm = openai_client.OpenAIChat("sk-x", "o-test")
    out, _ = await llm.chat_json([{"role": "user", "content": "hi"}], OutlineDraft)
    assert out.title == "Rain Check"
    assert len(calls) == 2 and "temperature" not in calls[1]


async def test_api_error_is_readable(monkeypatch):
    mock_openai(monkeypatch, lambda r: httpx.Response(401, json={"error": {"message": "Incorrect API key"}}))
    with pytest.raises(RuntimeError, match="401: Incorrect API key"):
        await openai_client.OpenAIChat("sk-bad", "m").chat_json([{"role": "user", "content": "x"}], OutlineDraft)


async def test_list_models_filters_chat_models(monkeypatch):
    data = [{"id": i} for i in ("gpt-4o-mini", "text-embedding-3-small", "whisper-1", "gpt-4o-audio-preview", "o3-mini")]
    mock_openai(monkeypatch, lambda r: httpx.Response(200, json={"data": data}))
    assert await openai_client.OpenAIChat("k", "m").list_models() == ["gpt-4o-mini", "o3-mini"]
