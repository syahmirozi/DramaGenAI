"""Export a series / drama as a zip and import it on another PC (here: another projects folder)."""
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import config, storage, transfer
from app.schemas import ProjectCreate
from tests.test_series import add_episode, outlined


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "pc1")
    config.PROJECTS_DIR.mkdir()


async def make_series():
    s = await outlined(3)
    sdir = storage.series_dir(s.id)
    (sdir / "characters").mkdir(parents=True, exist_ok=True)
    (sdir / "characters" / "c1_face_1.png").write_bytes(b"png")
    ep = add_episode(s, 1, "synopsis")
    edir = storage.project_dir(ep.id)
    (edir / "clips").mkdir(parents=True)
    (edir / "clips" / "s01.mp4").write_bytes(b"mp4" * 100)
    (edir / "render").mkdir()
    (edir / "render" / "seg.mp4").write_bytes(b"tmp")
    return s, ep


async def test_series_round_trip_to_another_pc(tmp_path, monkeypatch):
    s, ep = await make_series()
    z = transfer.export("series", s.id, tmp_path / "out.zip")
    names = zipfile.ZipFile(z).namelist()
    assert "manifest.json" in names and f"{s.id}/episodes/ep01/clips/s01.mp4" in names
    assert not any("/render/" in n for n in names)
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "pc2")  # the other PC
    config.PROJECTS_DIR.mkdir()
    r = transfer.import_zip(z)
    assert r.kind == "series" and r.id == s.id and r.renamed_from is None
    assert storage.load_series(s.id).title == s.title
    assert storage.load(ep.id).series_id == s.id
    assert (storage.project_dir(ep.id) / "clips" / "s01.mp4").read_bytes() == b"mp4" * 100


async def test_import_never_overwrites_a_taken_id(tmp_path):
    s, ep = await make_series()
    z = transfer.export("series", s.id, tmp_path / "out.zip")
    r = transfer.import_zip(z)  # same PC: the id is taken
    assert r.renamed_from == s.id and r.id != s.id and "imported copy" in r.title
    eps = storage.list_episodes(r.id)
    assert [e.id for e in eps] == [storage.episode_id(r.id, 1)] and eps[0].series_id == r.id
    assert storage.load_series(s.id).title == s.title  # the original is untouched


def test_standalone_drama_and_bad_zips(tmp_path):
    p = storage.create(ProjectCreate(premise="a maid and a CEO"))
    z = transfer.export("project", p.id, tmp_path / "p.zip")
    r = transfer.import_zip(z)
    assert r.kind == "project" and r.id != p.id and storage.load(r.id).premise == "a maid and a CEO"
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": transfer.FORMAT, "version": 1, "kind": "project", "id": "x1"}))
        zf.writestr("x1/../../escape.txt", "no")
    with pytest.raises(ValueError, match="unsafe"):
        transfer.import_zip(evil)
    plain = tmp_path / "plain.zip"
    with zipfile.ZipFile(plain, "w") as zf:
        zf.writestr("a.txt", "hi")
    with pytest.raises(ValueError, match="not a DramaGenAI export"):
        transfer.import_zip(plain)


async def test_export_and_import_routes(tmp_path):
    s, ep = await make_series()
    from app.main import app
    with TestClient(app) as c:
        r = c.get(f"/api/series/{s.id}/export")
        assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
        assert c.get(f"/api/projects/{ep.id}/export").status_code == 400  # episodes go with the series
        r2 = c.post("/api/import", files={"file": ("x.zip", r.content, "application/zip")})
        assert r2.status_code == 200 and r2.json()["renamed_from"] == s.id
        assert c.post("/api/import", files={"file": ("x.txt", b"hi", "text/plain")}).status_code == 400
