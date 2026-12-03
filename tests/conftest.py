"""Shared test setup.

app/config.py creates %APPDATA%\\DubStudio as soon as it is imported, so APPDATA is pointed at a temporary
folder before any test imports the app: tests never touch real projects, settings or keys.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="dubstudio-tests-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def profile(tmp_path, monkeypatch):
    """A fresh, empty account (own database and settings) for each test that uses storage."""
    from app import config, db

    monkeypatch.setattr(config, "PROFILES_DIR", tmp_path / "perfis")
    config.set_profile("teste")
    yield config
    db.close()
    config.set_profile(None)


@pytest.fixture
def no_secrets(monkeypatch):
    """No API key is configured (never reads the real Windows Credential Manager)."""
    from app import config

    monkeypatch.setattr(config, "get_secret", lambda name: "")
