"""Backend mode for the Rust (Tauri) window: the same Api, served on 127.0.0.1 instead of through pywebview.

    page  --POST /api/<method>-->  Api.<method>(*args)          (header X-Dubstudio-Token)
    page  <--GET /events (SSE)---  Api._push / Api._emit          (?t=<token>)
    page  <--GET /<file>---------  the ui folder (index.html, app.js, …)

The Rust shell starts `dubstudio.py --backend`, reads one line `@@dub {"ready": {...}}` from stdout and opens its
window at http://127.0.0.1:<port>/index.html#t=<token>. Things only the window can do (file dialogs, restart) are
asked back over the same pipe: `@@dub {"req": n, "kind": "pick_files", ...}`, answered on stdin with
`{"res": n, "files": [...]}`. When stdin closes (the window was closed) the backend exits.
"""
import json
import mimetypes
import os
import queue
import re
import secrets
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import errors

PREFERRED_PORT = 47615  # fixed when free, so the page keeps its browser storage (theme) between runs
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json"}


class Events:
    """Fan-out of pushes to every open page (normally one)."""

    def __init__(self):
        self._clients, self._lock = [], threading.Lock()

    def send(self, msg):
        data = json.dumps(msg, ensure_ascii=False, default=str)
        with self._lock:
            for q in self._clients:
                q.put(data)

    def subscribe(self):
        q = queue.Queue()
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)


def public_methods(api):
    return {n for n in dir(api) if not n.startswith("_") and callable(getattr(api, n))}


def make_handler(api, ui_dir: Path, token: str, events: Events, allowed_hosts):
    methods = public_methods(api)
    ui_dir = ui_dir.resolve()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):  # quiet: the console is the Rust shell's log
            pass

        def _host_ok(self):
            return self.headers.get("Host", "") in allowed_hosts  # blocks DNS-rebinding pages from other sites

        def _reply(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            if not self._host_ok():
                return self._reply(403, b"{}")
            url = urlparse(self.path)
            if url.path == "/events":
                if not secrets.compare_digest(parse_qs(url.query).get("t", [""])[0], token):
                    return self._reply(403, b"{}")
                return self._stream()
            rel = url.path.lstrip("/") or "index.html"
            f = (ui_dir / rel).resolve()
            if not f.is_relative_to(ui_dir) or not f.is_file():
                return self._reply(404, b"not found", "text/plain")
            ctype = TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            self._reply(200, f.read_bytes(), ctype)

        def do_POST(self):  # noqa: N802
            # read the body first, even of a refused call: left in the connection it would be taken for the next request
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if not self._host_ok() or not secrets.compare_digest(self.headers.get("X-Dubstudio-Token", ""), token):
                return self._reply(403, b'{"ok": false, "error": "acesso negado"}')
            name = urlparse(self.path).path.removeprefix("/api/")
            if name not in methods:
                return self._reply(404, b'{"ok": false, "error": "m\\u00e9todo desconhecido"}')
            try:
                body = json.loads(raw or b"{}")
                result = getattr(api, name)(*body.get("args", []))
                out = {"ok": True, "result": result}
            except Exception as e:  # noqa: BLE001 - every failure goes back to the page as a message
                traceback.print_exc()
                out = {"ok": False, "error": errors.friendly(e)}
            self._reply(200, json.dumps(out, ensure_ascii=False, default=str).encode("utf-8"))

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            q = events.subscribe()
            try:
                self.wfile.write(b": ok\n\n")
                self.wfile.flush()
                while True:
                    try:
                        data = q.get(timeout=15)
                        self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")  # notices a closed page
                    self.wfile.flush()
            except OSError:
                pass
            finally:
                events.unsubscribe(q)
                self.close_connection = True

    return Handler


class Shell:
    """Talks to the Rust window over stdin/stdout. Stands in for the pywebview window inside Api."""

    def __init__(self, out=None, inp=None):
        self._out, self._inp = out or sys.stdout, inp or sys.stdin
        self._lock, self._n, self._waiting = threading.Lock(), 0, {}

    def say(self, msg):
        with self._lock:
            self._out.write("@@dub " + json.dumps(msg, ensure_ascii=False) + "\n")
            self._out.flush()

    def ask(self, msg, timeout=None):
        with self._lock:
            self._n += 1
            n = self._n
            box = self._waiting[n] = {"ev": threading.Event()}
        self.say({**msg, "req": n})
        box["ev"].wait(timeout)
        self._waiting.pop(n, None)
        return box.get("res") or {}

    def listen(self, on_close):
        """Read answers until the window closes stdin."""
        for line in self._inp:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            box = self._waiting.get(msg.get("res"))
            if box:
                box["res"] = msg
                box["ev"].set()
        on_close()

    # --- what Api asks of its window ---
    def pick_files(self, file_types, multiple):
        filters = []
        for t in file_types:  # "Vídeos (*.mp4;*.mov)" -> ["Vídeos", ["mp4", "mov"]]
            m = re.match(r"(.*?)\s*\((.*)\)", t)
            if m:
                exts = [e.split(".")[-1] for e in m.group(2).split(";") if e.strip() not in ("*.*", "*")]
                filters.append([m.group(1), exts])
        return list(self.ask({"kind": "pick_files", "filters": filters, "multiple": bool(multiple)}).get("files") or [])

    def restart(self):
        self.say({"cmd": "restart"})


def serve(api, ui_dir, shell: Shell, port=PREFERRED_PORT):
    events = Events()
    api._out = events.send
    api._window = shell
    token = secrets.token_urlsafe(24)
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), None)
    except OSError:  # the fixed port is taken (another copy?): any free one
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = httpd.server_address[1]
    httpd.RequestHandlerClass = make_handler(api, Path(ui_dir), token, events,
                                             {f"127.0.0.1:{port}", f"localhost:{port}"})
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port, token


def run_backend(api, ui_dir):
    """Entry point of `dubstudio.py --backend`. Never returns: exits when the window closes."""
    proto = sys.stdout
    sys.stdout = sys.stderr  # stray prints and tracebacks must not mix with the protocol
    shell = Shell(out=proto)
    httpd, port, token = serve(api, ui_dir, shell)
    shell.say({"ready": {"port": port, "token": token}})
    shell.listen(lambda: None)
    httpd.shutdown()
    os._exit(0)
