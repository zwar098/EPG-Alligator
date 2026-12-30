"""Environment settings by their new names, and by the ones from before 0.10.0."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(config, "OLD_NAMES_USED", [])
    for name in ("EPGALLIGATOR_LOG_LEVEL", "EPGAGG_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)


def test_new_name_then_old_then_default(monkeypatch):
    assert config.env("LOG_LEVEL", "INFO") == "INFO" and config.OLD_NAMES_USED == []
    monkeypatch.setenv("EPGAGG_LOG_LEVEL", "DEBUG")
    assert config.env("LOG_LEVEL", "INFO") == config.env("LOG_LEVEL", "INFO") == "DEBUG"
    assert config.OLD_NAMES_USED == ["LOG_LEVEL"]
    config.OLD_NAMES_USED.clear()
    monkeypatch.setenv("EPGALLIGATOR_LOG_LEVEL", "WARNING")
    assert config.env("LOG_LEVEL", "INFO") == "WARNING" and config.OLD_NAMES_USED == []


def test_the_log_names_the_new_one(monkeypatch, caplog):
    from app.main import app
    monkeypatch.setattr(config, "OLD_NAMES_USED", ["FRAME_ANCESTORS"])
    with caplog.at_level(logging.INFO), TestClient(app):
        pass
    assert "EPGAGG_FRAME_ANCESTORS is now EPGALLIGATOR_FRAME_ANCESTORS. The old name still works" in caplog.text


def test_nothing_else_reads_or_sets_the_old_names():
    root = Path(__file__).resolve().parents[2]
    files = [*(root / "backend" / "app").rglob("*.py"), root / "Dockerfile", root / "docker-compose.yml", root / "README.md"]
    assert [f.name for f in files if "EPGAGG_" in f.read_text(encoding="utf-8")] == ["config.py", "main.py"]
