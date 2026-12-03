"""Every module imports and the UI calls only methods the Python side has."""
import importlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODULES = sorted(p.stem for p in (ROOT / "app").glob("*.py") if p.stem != "__init__")


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name):
    importlib.import_module(f"app.{name}")


def test_ui_calls_existing_api_methods():
    from app.api import Api

    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    # most calls go through call("method", ...); a few use api.method(...) directly
    called = set(re.findall(r"\bcall\(\s*[\"'](\w+)[\"']", js)) | set(re.findall(r"\bapi\.(\w+)\(", js))
    assert called, "no API calls found in app.js: the pattern needs updating"
    missing = sorted(m for m in called if not hasattr(Api, m))
    assert not missing, f"app.js calls methods that app/api.py doesn't have: {missing}"
