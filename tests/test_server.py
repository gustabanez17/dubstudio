"""Backend mode for the Rust (Tauri) window: the local server and the stdin/stdout talk with the window."""
import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from app import server


class FakeApi:
    def __init__(self):
        self._window = None
        self._out = None

    def add(self, a, b):
        return a + b

    def boom(self):
        raise ModuleNotFoundError("No module named 'yt_dlp'", name="yt_dlp")

    def _secret(self):
        return "never"


class FakeShell:
    def pick_files(self, types, multiple):
        return ["C:/v.mp4"]


@pytest.fixture
def srv(tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<h1>oi</h1>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope")
    api = FakeApi()
    httpd, port, token = server.serve(api, ui, FakeShell(), port=0)
    yield api, port, token
    httpd.shutdown()


def post(port, name, args, token, host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{name}", data=json.dumps({"args": args}).encode(),
                                 headers={"X-Dubstudio-Token": token, **({"Host": host} if host else {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def test_calls_public_methods_with_the_token(srv):
    api, port, token = srv
    assert post(port, "add", [2, 3], token) == (200, {"ok": True, "result": 5})
    code, out = post(port, "boom", [], token)
    assert code == 200 and out["ok"] is False and "instalador" in out["error"]  # friendly message, as in the app


def test_refuses_without_token_private_methods_and_other_hosts(srv):
    _, port, token = srv
    assert post(port, "add", [1, 1], "wrong")[0] == 403
    assert post(port, "_secret", [], token)[0] == 404
    assert post(port, "add", [1, 1], token, host="evil.example:80")[0] == 403


def test_serves_only_the_ui_folder(srv):
    _, port, _ = srv
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
        assert b"oi" in r.read() and r.headers["Content-Type"].startswith("text/html")
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/..%2fsecret.txt", timeout=5)


def test_pushes_reach_the_page_as_events(srv):
    api, port, token = srv
    got = []

    def read():
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/events?t={token}", timeout=5) as r:
            for line in r:
                if line.startswith(b"data: "):
                    got.append(json.loads(line[6:]))
                    return
    t = threading.Thread(target=read)
    t.start()
    for _ in range(50):  # wait for the page to subscribe
        if t.is_alive():  # sent again until the stream (opened in the thread) has subscribed
            api._out({"type": "task", "args": ["t1", "done", {"n": 1}]})
        t.join(0.1)
        if got:
            break
    assert got[0] == {"type": "task", "args": ["t1", "done", {"n": 1}]}


def test_shell_asks_the_window_for_files():
    out = io.StringIO()
    shell = server.Shell(out=out, inp=io.StringIO())
    res = {}

    def ask():
        res["files"] = shell.pick_files(("Vídeos (*.mp4;*.mov)", "Todos os arquivos (*.*)"), True)
    t = threading.Thread(target=ask)
    t.start()
    for _ in range(50):
        if out.getvalue():
            break
        t.join(0.02)
    msg = json.loads(out.getvalue().removeprefix("@@dub "))
    assert msg["kind"] == "pick_files" and msg["multiple"] is True
    assert msg["filters"] == [["Vídeos", ["mp4", "mov"]], ["Todos os arquivos", []]]
    shell._inp = io.StringIO(json.dumps({"res": msg["req"], "files": ["C:/a.mp4"]}) + "\n")
    shell.listen(lambda: None)
    t.join(2)
    assert res["files"] == ["C:/a.mp4"]


def test_api_pushes_go_to_the_page_in_backend_mode(profile):
    from app.api import Api

    sent = []
    api = Api()
    api._out = sent.append
    api._push("t", "progress", "Baixando… 10%")
    api._emit("prep", 3, None)
    assert sent == [{"type": "task", "args": ["t", "progress", "Baixando… 10%"]}, {"type": "event", "args": ["prep", 3, None]}]


def test_a_refused_call_does_not_break_the_next_request_on_the_same_connection(srv):
    import http.client

    _, port, token = srv
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("POST", "/api/add", body=json.dumps({"args": [1, 2]}), headers={"X-Dubstudio-Token": "wrong"})
    r = c.getresponse()
    assert r.status == 403
    r.read()
    c.request("GET", "/index.html")  # same keep-alive connection
    r = c.getresponse()
    assert r.status == 200 and b"oi" in r.read()
