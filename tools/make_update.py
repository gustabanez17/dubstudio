"""Build the in-app update package: dist/dubstudio-update.zip (+ .sha256).

Usage: python tools/make_update.py [expected_tag]
Fails if app/version.py doesn't match the tag (e.g. v1.2.0), so a release can't ship the wrong version.
"""
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / "app" / "version.py").read_text(encoding="utf-8")
version = re.search(r'VERSION = "([^"]+)"', src).group(1)
min_runtime = int(re.search(r"MIN_RUNTIME = (\d+)", src).group(1))
if len(sys.argv) > 1 and sys.argv[1].lstrip("v") != version:
    sys.exit(f"app/version.py says {version} but the tag is {sys.argv[1]}")

out = ROOT / "dist" / "dubstudio-update.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", json.dumps({"version": version, "min_runtime": min_runtime}))
    for folder in ("app", "ui"):
        for f in sorted((ROOT / folder).rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(ROOT).as_posix())
digest = hashlib.sha256(out.read_bytes()).hexdigest()
(out.parent / (out.name + ".sha256")).write_text(f"{digest}  {out.name}\n", encoding="utf-8")
print(f"{out} {version} runtime>={min_runtime} sha256={digest}")
