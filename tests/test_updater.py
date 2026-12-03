"""The in-app updater installs code on every user's PC, so it is tested against broken and hostile packages."""
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from app import updater
from app.version import MIN_RUNTIME, VERSION

ROOT = Path(__file__).resolve().parent.parent


def release(tag="v9.0.0", assets=(updater.ASSET, updater.ASSET + ".sha256")):
    return {"tag_name": tag, "html_url": "https://example.invalid/rel", "body": "novidades",
            "assets": [{"name": a, "browser_download_url": f"https://example.invalid/{a}"} for a in assets]}


def package(files, version="9.0.0", min_runtime=1):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps({"version": version, "min_runtime": min_runtime}))
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class _Resp:
    def __init__(self, text):
        self.text = text


@pytest.fixture
def server(tmp_path, monkeypatch):
    """Fake GitHub: set state['zip'] (and optionally state['sha']) before calling install()."""
    state = {"release": release()}
    monkeypatch.setattr(updater, "UPD_DIR", tmp_path / "updates")
    monkeypatch.setattr(updater, "_latest", lambda: state["release"])
    monkeypatch.setattr(updater, "_download", lambda url, on_pct: state["zip"])
    monkeypatch.setattr(updater.requests, "get", lambda url, **kw: _Resp(
        state.get("sha") or hashlib.sha256(state["zip"]).hexdigest() + "  dubstudio-update.zip\n"))
    return state


def test_version_compare():
    assert updater._ver("v1.0.10") > updater._ver("1.0.9")
    assert updater._ver("1.2.0") == (1, 2, 0)


def test_check_offers_only_newer_releases_with_the_package(monkeypatch):
    monkeypatch.setattr(updater, "_latest", lambda: release("v9.0.0"))
    assert updater.check()["available"] is True
    monkeypatch.setattr(updater, "_latest", lambda: release(f"v{VERSION}"))
    assert updater.check()["available"] is False
    monkeypatch.setattr(updater, "_latest", lambda: release("v9.0.0", assets=["Dubstudio-Setup.exe"]))
    assert updater.check()["available"] is False
    monkeypatch.setattr(updater, "_latest", lambda: None)
    assert updater.check()["available"] is False


def test_install_writes_only_app_and_ui(server, tmp_path):
    server["zip"] = package({
        "app/api.py": "# novo",
        "ui/index.html": "<html>",
        "../fora.py": "mal",
        "app/../../fora2.py": "mal",
        "outra/pasta.txt": "mal",
    })
    assert updater.install() == {"version": "9.0.0"}
    final = updater.UPD_DIR / "9.0.0"
    assert (final / "app" / "api.py").read_text() == "# novo"
    assert (final / "ui" / "index.html").exists()
    assert not (final / "outra").exists()
    assert not list(tmp_path.rglob("fora*.py"))
    assert json.loads((updater.UPD_DIR / "current.json").read_text())["version"] == "9.0.0"


def test_install_removes_older_updates(server):
    old = updater.UPD_DIR / "8.0.0" / "app"
    old.mkdir(parents=True)
    server["zip"] = package({"app/api.py": "#"})
    updater.install()
    assert not old.exists()


def test_install_rejects_corrupted_download(server):
    server["zip"] = package({"app/api.py": "#"})
    server["sha"] = "0" * 64
    with pytest.raises(RuntimeError, match="corrompido"):
        updater.install()
    assert not (updater.UPD_DIR / "current.json").exists()


def test_install_rejects_package_for_newer_runtime(server, monkeypatch):
    monkeypatch.setenv("DUBSTUDIO_RUNTIME", "1")
    server["zip"] = package({"app/api.py": "#"}, min_runtime=2)
    with pytest.raises(RuntimeError, match="instalador novo"):
        updater.install()


def test_install_rejects_incomplete_package(server):
    server["zip"] = package({"ui/index.html": "<html>"})
    with pytest.raises(RuntimeError, match="incompleto"):
        updater.install()
    assert not (updater.UPD_DIR / "9.0.0").exists()


def test_install_without_package_asset(server):
    server["release"] = release(assets=["Dubstudio-Setup.exe"])
    with pytest.raises(RuntimeError, match="pacote"):
        updater.install()


def test_runtime_matches_the_exe():
    src = (ROOT / "dubstudio.py").read_text(encoding="utf-8")
    assert f"RUNTIME = {MIN_RUNTIME}" in src or MIN_RUNTIME <= int(src.split("RUNTIME = ")[1].split()[0])


def test_make_update_refuses_wrong_tag():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "make_update.py"), "v0.0.0-errada"],
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert "app/version.py says" in r.stderr
