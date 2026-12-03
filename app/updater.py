"""In-app updates from GitHub Releases.

Each release publishes a small `dubstudio-update.zip` (the app/ and ui/ folders + manifest.json) and its
SHA-256. Installing it unpacks to %APPDATA%\\DubStudio\\updates\\<version>\\ and dubstudio.py loads that code on
the next start, so a new .exe is only needed when the runtime (libraries) changes.
"""
import hashlib
import io
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

import requests

from . import config
from .version import REPO, VERSION

UPD_DIR = config.ROOT_DIR / "updates"  # shared by every account
ASSET = "dubstudio-update.zip"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "DubStudio-updater"}


def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3])


def runtime():
    return int(os.environ.get("DUBSTUDIO_RUNTIME", "1"))


def _latest():
    r = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", headers=HEADERS, timeout=20)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def _download(url, on_pct):
    """Download with a percentage for the update pop-up."""
    with requests.get(url, headers=HEADERS, timeout=60, stream=True) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length") or 0)
        buf, last = bytearray(), -1
        for chunk in r.iter_content(64 * 1024):
            buf += chunk
            pct = int(len(buf) * 100 / total) if total else 0
            if pct != last:
                on_pct(pct)
                last = pct
        return bytes(buf)


def check():
    rel = _latest()
    info = {"current": VERSION, "latest": VERSION, "available": False, "notes": "", "url": f"https://github.com/{REPO}/releases"}
    if not rel:
        return info
    latest = rel["tag_name"].lstrip("v")
    has_asset = any(a["name"] == ASSET for a in rel.get("assets", []))
    info.update(latest=latest, notes=(rel.get("body") or "")[:2000], url=rel["html_url"],
                available=has_asset and _ver(latest) > _ver(VERSION))
    return info


def install(progress=lambda m: None):
    rel = _latest()
    if not rel:
        raise RuntimeError("Nenhuma versão publicada ainda.")
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    if ASSET not in assets or ASSET + ".sha256" not in assets:
        raise RuntimeError("A versão publicada não tem o pacote de atualização.")
    progress(f"Baixando a versão {rel['tag_name']}… 0%")
    data = _download(assets[ASSET], lambda pct: progress(f"Baixando a versão {rel['tag_name']}… {pct}%"))
    expected = requests.get(assets[ASSET + ".sha256"], headers=HEADERS, timeout=30).text.split()[0].lower()
    if hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError("O arquivo baixado está corrompido (SHA-256 diferente). Tente de novo.")

    zf = zipfile.ZipFile(io.BytesIO(data))
    manifest = json.loads(zf.read("manifest.json"))
    version = manifest["version"]
    if manifest.get("min_runtime", 1) > runtime():
        raise RuntimeError(f"A versão {version} precisa do instalador novo do DubStudio. Baixe em: {rel['html_url']}")

    progress("Instalando…")
    UPD_DIR.mkdir(parents=True, exist_ok=True)
    tmp = UPD_DIR / f".{version}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    for name in zf.namelist():
        parts = name.replace("\\", "/").split("/")
        if parts[0] not in ("app", "ui", "manifest.json") or ".." in parts or name.startswith("/"):
            continue  # only our folders; never write outside the update dir
        if name.endswith("/"):
            continue
        out = tmp.joinpath(*parts)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(zf.read(name))
    if not (tmp / "app" / "api.py").exists():
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("Pacote de atualização incompleto.")
    final = UPD_DIR / version
    shutil.rmtree(final, ignore_errors=True)
    tmp.rename(final)
    (UPD_DIR / "current.json").write_text(json.dumps({"version": version, "min_runtime": manifest.get("min_runtime", 1)}),
                                          encoding="utf-8")
    # keep only the new update (and the one running now: it may still import modules until the restart)
    running = Path(__file__).resolve().parent.parent
    for d in UPD_DIR.iterdir():
        if d.is_dir() and d.name != version and d.resolve() != running:
            shutil.rmtree(d, ignore_errors=True)
    return {"version": version}
