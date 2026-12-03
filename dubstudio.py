"""Dubstudio — desktop app entry point (built as dubstudio.exe).

This file is frozen into the .exe and never updated. On start it loads the newest installed update
(%APPDATA%\\DubStudio\\updates, see app/updater.py) if it is compatible, otherwise the code bundled in the .exe.
"""
import importlib
import importlib.util
import json
import os
import re
import sys
import traceback
from pathlib import Path

RUNTIME = 1  # bump (with app/version.py MIN_RUNTIME) when the .exe itself must be rebuilt
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
UPD_DIR = Path(os.environ.get("APPDATA", Path.home())) / "DubStudio" / "updates"


def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3])


def load_app():
    """Return (Api class, ui folder)."""
    os.environ["DUBSTUDIO_RUNTIME"] = str(RUNTIME)
    cur = UPD_DIR / "current.json"
    if "--no-update" not in sys.argv and cur.exists():
        try:
            from app.version import VERSION as bundled

            info = json.loads(cur.read_text(encoding="utf-8"))
            d = UPD_DIR / info["version"]
            if info.get("min_runtime", 1) <= RUNTIME and _ver(info["version"]) > _ver(bundled) and (d / "app" / "api.py").exists():
                spec = importlib.util.spec_from_file_location("app_live", d / "app" / "__init__.py",
                                                              submodule_search_locations=[str(d / "app")])
                mod = importlib.util.module_from_spec(spec)
                sys.modules["app_live"] = mod
                spec.loader.exec_module(mod)
                return importlib.import_module("app_live.api").Api, d / "ui"
        except Exception:  # noqa: BLE001 - a broken update must never stop the app from opening
            traceback.print_exc()
            for k in [k for k in sys.modules if k == "app_live" or k.startswith("app_live.")]:
                del sys.modules[k]
            cur.unlink(missing_ok=True)
    from app.api import Api

    return Api, BASE / "ui"


APP_ID = "gustabanez17.Dubstudio"


def own_taskbar_identity():
    """Group the taskbar button under Dubstudio, not under python.exe (matters when run from source)."""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:  # noqa: BLE001 - not Windows / very old Windows: cosmetic only
        pass


def set_window_icon(ico):
    """Put the Dubstudio icon on this process's windows (title bar, Alt+Tab and taskbar).

    The frozen .exe already carries the icon; run from source the window would show python.exe's logo."""
    try:
        import ctypes
        from ctypes import wintypes

        u32 = ctypes.windll.user32
        u32.LoadImageW.restype = wintypes.HANDLE
        u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        big = u32.LoadImageW(None, str(ico), 1, 256, 256, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
        small = u32.LoadImageW(None, str(ico), 1, 32, 32, 0x10)
        pid = os.getpid()

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            owner = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and u32.IsWindowVisible(hwnd):
                u32.SendMessageW(hwnd, 0x0080, 1, big or small)   # WM_SETICON, ICON_BIG
                u32.SendMessageW(hwnd, 0x0080, 0, small or big)   # ICON_SMALL
            return True
        u32.EnumWindows(each, 0)
    except Exception:  # noqa: BLE001 - cosmetic only
        traceback.print_exc()


def main():
    if "--backend" in sys.argv:  # started by the Rust (Tauri) window: no window here, only the local server
        Api, ui = load_app()
        try:
            from app_live.server import run_backend
        except ImportError:
            from app.server import run_backend
        run_backend(Api(), ui)
    import webview

    own_taskbar_identity()
    Api, ui = load_app()
    api = Api()
    window = webview.create_window("Dubstudio", str(ui / "index.html"), js_api=api,
                                   width=1360, height=860, min_size=(1100, 700))
    api._window = window
    ico = BASE / "ui" / "img" / "icon.ico"
    window.events.shown += lambda: set_window_icon(ico)
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
