import pytest

from app import config


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path_factory, monkeypatch):
    """Keep metrics.jsonl and other data/ writes out of the real data folder during tests."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path_factory.mktemp("data"))
