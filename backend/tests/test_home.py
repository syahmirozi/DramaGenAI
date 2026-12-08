"""Data folder choice: a pointer file at a fixed place; switching copies settings and never moves projects."""
import json

import pytest

from app import config, home


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    old = tmp_path / "old"
    (old / "data").mkdir(parents=True)
    (old / "projects" / "s1").mkdir(parents=True)
    (old / "data" / "settings.json").write_text(json.dumps({"mode": "claude"}), encoding="utf-8")
    (old / "data" / "metrics.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", old)
    monkeypatch.setattr(config, "DATA_DIR", old / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", old / "projects")
    monkeypatch.setattr(config, "HOME_POINTER", tmp_path / "appdata" / "home.json")
    monkeypatch.delenv("DRAMAGEN_HOME", raising=False)
    return old, tmp_path / "D_drive" / "DramaGenAI"


def test_first_run_until_a_folder_is_chosen(dirs):
    old, new = dirs
    assert home.info().first_run
    got = home.choose(f' "{new}" ')
    assert not got.first_run and got.restart_needed and got.chosen == str(new)
    assert json.loads(config.HOME_POINTER.read_text())["home"] == str(new)


def test_switching_copies_settings_and_keeps_projects_in_place(dirs):
    old, new = dirs
    home.choose(str(new))
    s = json.loads((new / "data" / "settings.json").read_text())
    assert s["mode"] == "claude" and s["workspace"] == str(old / "projects")
    assert (new / "data" / "metrics.jsonl").is_file() and (old / "projects" / "s1").is_dir()


def test_existing_settings_in_the_new_folder_are_never_overwritten(dirs):
    old, new = dirs
    (new / "data").mkdir(parents=True)
    (new / "data" / "settings.json").write_text(json.dumps({"mode": "server"}), encoding="utf-8")
    home.choose(str(new))
    assert json.loads((new / "data" / "settings.json").read_text()) == {"mode": "server"}


def test_bad_folders_are_refused(dirs):
    with pytest.raises(ValueError, match="full folder path"):
        home.choose("relative\path")
    assert not config.HOME_POINTER.exists()
