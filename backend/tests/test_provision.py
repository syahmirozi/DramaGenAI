"""Startup check + install (provision.py): what each mode needs, presence checks, resumable downloads."""
import httpx
import pytest

from app import config, provision, settings_store
from app.models_manifest import GROUPS
from app.settings_store import SettingsUpdate


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_store, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(config, "ENGINES_DIR", tmp_path / "engines")
    comfy = tmp_path / "ComfyUI"
    (comfy / "models").mkdir(parents=True)
    (comfy / "custom_nodes").mkdir()
    (comfy / "main.py").write_text("")
    (comfy / "python.exe").write_text("")
    monkeypatch.delenv("COMFY_MODELS", raising=False)
    s = settings_store.load()
    settings_store.update(SettingsUpdate(local=s.local.model_copy(update={
        "comfy_dir": str(comfy), "comfy_python": str(comfy / "python.exe")})))
    provision.provisioner.status = provision.SetupStatus()


def mock_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(provision.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def put(s, item, data=b"x"):
    p = provision.comfy_models(s) / item[3] / item[4]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def test_each_mode_needs_its_own_groups():
    s = settings_store.update(SettingsUpdate(mode="server"))
    assert provision.needed_groups(s) == []
    s = settings_store.update(SettingsUpdate(mode="claude"))
    need = provision.needed_groups(s)
    assert need[:4] == ["nodes", "sdxl", "wan5b", "voices"] and "ollama" not in need
    assert {"voices", "music", "foley"} <= set(need)
    s = settings_store.update(SettingsUpdate(mode="local", local=s.local.model_copy(update={
        "image_model": "qwen_edit", "video_sets": ["vace"], "voice_engine": "kokoro", "music": False, "foley": False})))
    need = provision.needed_groups(s)
    assert "qwenedit" in need and "sdxl" not in need and "vace" in need and "ollama" in need
    assert "voices" not in need and "music" not in need


def test_video_sets_default_to_the_ones_on_disk():
    s = settings_store.update(SettingsUpdate(mode="claude"))
    assert "vace" not in provision.needed_groups(s)
    for item in GROUPS["vace"].items:
        put(s, item)
    assert "vace" in provision.needed_groups(s)


async def test_missing_lists_items_not_on_disk(monkeypatch):
    async def no_ollama():
        return None
    monkeypatch.setattr(provision, "ollama_tags", no_ollama)
    s = settings_store.update(SettingsUpdate(mode="claude"))
    first = GROUPS["wan5b"].items[0]
    put(s, first)
    todo = await provision.missing(s, ["wan5b"])
    assert [i for _, i in todo] == list(GROUPS["wan5b"].items[1:])
    info = {g.key: g for g in await provision.groups(s)}
    assert not info["wan5b"].installed and info["wan5b"].needed and not info["ltx23"].needed


async def test_download_resumes_a_partial_file(monkeypatch, tmp_path):
    body = b"0123456789" * 100
    seen = []

    def handler(req):
        rng = req.headers.get("range")
        seen.append(rng)
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        return httpx.Response(206 if rng else 200, content=body[start:])
    mock_http(monkeypatch, handler)
    dest = tmp_path / "m" / "model.safetensors"
    dest.parent.mkdir()
    (dest.parent / "model.safetensors.part").write_bytes(body[:400])
    st = provision.ItemStatus(id="x", group="g", label="model", kind="hf")
    await provision.download("https://hf/x", dest, st)
    assert dest.read_bytes() == body and seen == ["bytes=400-"] and st.done_bytes == len(body)


async def test_install_downloads_files_and_reports_failures(monkeypatch):
    async def no_ollama():
        return None
    monkeypatch.setattr(provision, "ollama_tags", no_ollama)

    def handler(req):
        if "lightx2v_cfg_step_distill" in str(req.url):
            return httpx.Response(404, text="gone")
        return httpx.Response(200, content=b"weights")
    mock_http(monkeypatch, handler)
    monkeypatch.setattr(provision.asyncio, "sleep", _no_sleep)
    s = settings_store.update(SettingsUpdate(mode="claude"))
    st = await provision.provisioner.install(s, keys=["wan5b", "vace"])
    by = {x.label: x for x in st.items}
    assert by["wan2.2_ti2v_5B_fp16.safetensors"].state == "done"
    assert st.state == "failed" and "404" in st.message
    assert (provision.comfy_models(s) / "unet" / "Wan2.1_14B_VACE-Q4_K_S.gguf").read_bytes() == b"weights"
    # nothing left to do for wan5b now
    assert await provision.missing(s, ["wan5b"]) == []
    # a file that disappears (deleted as corrupt) is installed again, not skipped as "done"
    (provision.comfy_models(s) / "vae" / "wan2.2_vae.safetensors").unlink()
    st = await provision.provisioner.install(s, keys=["wan5b"])
    assert (provision.comfy_models(s) / "vae" / "wan2.2_vae.safetensors").is_file()


async def _no_sleep(*_a):
    pass


def test_engine_marker_tracks_the_package_list(tmp_path):
    s = settings_store.load()
    py = provision.audio_python()
    py.parent.mkdir(parents=True)
    py.write_text("")
    assert not provision.present(("engine",), s)
    provision._engine_marker().write_text(provision._packages_hash(), encoding="utf-8")
    assert provision.present(("engine",), s)
    provision._engine_marker().write_text("old", encoding="utf-8")
    assert not provision.present(("engine",), s)


async def test_no_comfyui_means_no_comfy_downloads_and_a_clear_message(monkeypatch, tmp_path):
    """Another PC without ComfyUI: don't pour models into an empty folder, say what to do."""
    async def no_ollama():
        return None
    monkeypatch.setattr(provision, "ollama_tags", no_ollama)
    fetched = []

    def handler(req):
        fetched.append(str(req.url))
        return httpx.Response(200, content=b"x")
    mock_http(monkeypatch, handler)
    s = settings_store.load()
    s = settings_store.update(SettingsUpdate(mode="claude", local=s.local.model_copy(update={
        "comfy_dir": str(tmp_path / "nowhere"), "comfy_python": str(tmp_path / "nowhere" / "python.exe")})))
    st = await provision.provisioner.install(s, keys=["wan5b"])
    assert st.state == "failed" and "ComfyUI isn't installed" in st.message and "Claude + server" in st.message
    assert not [u for u in fetched if "huggingface" in u] and not (tmp_path / "nowhere").exists()


async def test_a_running_comfyui_desktop_tells_where_models_and_nodes_go(monkeypatch, tmp_path):
    """ComfyUI Desktop keeps models/custom_nodes in its own base folder: ask the running ComfyUI."""
    base = tmp_path / "Documents" / "ComfyUI"
    (base / ".venv" / "Scripts").mkdir(parents=True)
    (base / ".venv" / "Scripts" / "python.exe").write_text("")

    def handler(req):
        if req.url.path.endswith("/internal/folder_paths"):
            return httpx.Response(200, json={"checkpoints": [str(base / "models" / "checkpoints")],
                                             "custom_nodes": [str(base / "custom_nodes")]})
        return httpx.Response(200, content=b"weights")
    mock_http(monkeypatch, handler)
    s = settings_store.load()
    s = settings_store.update(SettingsUpdate(mode="claude", local=s.local.model_copy(update={
        "comfy_dir": str(tmp_path / "not-here"), "comfy_python": str(tmp_path / "not-here" / "python.exe")})))
    layout = await provision.discover_comfy()
    assert layout.models == base / "models" and layout.python == base / ".venv" / "Scripts" / "python.exe"
    assert provision.comfy_problem(s) is None
    await provision.provisioner.install(s, keys=["wan5b"])
    assert (base / "models" / "vae" / "wan2.2_vae.safetensors").read_bytes() == b"weights"
