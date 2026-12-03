"""Preparing a video: progress bar percentages, friendly errors and the failure kept on the job."""
import subprocess

import pytest

from app import db, errors, media, transcribe
from app.api import Api, Prep

from test_translator import Fake, payload


class Clock:
    t = 0.0

    def __call__(self):
        self.t += 1.0  # every update is sent (no throttling in tests)
        return self.t


def test_prep_spreads_the_stages_over_one_bar():
    sent = []
    p = Prep(["download", "transcribe", "translate"], sent.append, now=Clock())
    p.stage("download")
    p("Baixando o vídeo… 50%", 0.5)
    assert sent[-1]["pct"] == 15 and sent[-1]["step"] == 1 and sent[-1]["steps"] == 3
    p.stage("transcribe")
    assert sent[-1]["pct"] == 30 and sent[-1]["waiting"] is True
    p("Carregando Whisper…")  # no measure: the bar keeps its place and pulses
    assert sent[-1]["pct"] == 30 and sent[-1]["waiting"] is True
    p("Transcrevendo… 50%", 0.5)
    assert sent[-1]["pct"] == 55 and sent[-1]["waiting"] is False
    p.stage("translate", (1, 2))  # second of two languages
    assert sent[-1]["pct"] == 90
    p("Adaptando para Inglês… 9/18")  # read from the translator's message
    assert sent[-1]["pct"] == 95
    p("Transcrevendo… 10%", 0.1)  # never goes back
    assert sent[-1]["pct"] == 95


def test_prep_without_download_uses_the_whole_bar_for_the_rest():
    sent = []
    p = Prep(["translate"], sent.append, now=Clock())
    p.stage("translate")
    p("Adaptando para Inglês… 6/12")
    assert sent[-1]["pct"] == 50 and sent[-1]["steps"] == 1
    p("Adaptando para Inglês… 12/12")
    assert sent[-1]["pct"] == 99  # 100 only when it is really over


def test_prep_throttles_updates():
    sent, t = [], [0.0]
    p = Prep(["download"], sent.append, now=lambda: t[0])
    p.stage("download")
    for i in range(10):
        p(f"{i}", i / 10)
    assert len(sent) == 1  # same instant: only the stage change went out
    t[0] = 1.0
    p("x", 0.95)
    assert len(sent) == 2


def test_download_fraction_counts_video_and_audio_as_one():
    info = {"requested_formats": [{"format_id": "137"}, {"format_id": "140"}]}
    half_video = {"total_bytes": 100, "downloaded_bytes": 50, "info_dict": {**info, "format_id": "137"}}
    half_audio = {"total_bytes": 10, "downloaded_bytes": 5, "info_dict": {**info, "format_id": "140"}}
    assert media.download_fraction(half_video) == 0.25
    assert media.download_fraction(half_audio) == 0.75
    assert media.download_fraction({"total_bytes_estimate": 200, "downloaded_bytes": 50, "info_dict": {}}) == 0.25
    assert media.download_fraction({"downloaded_bytes": 50}) is None


@pytest.mark.parametrize("exc,expected", [
    (ModuleNotFoundError("No module named 'yt_dlp'", name="yt_dlp"), "baixar vídeos do YouTube"),
    (RuntimeError("\x1b[0;31mERROR:\x1b[0m [youtube] abc123def45: Private video. Sign in if you've been granted access"),
     "privado"),
    (RuntimeError("ERROR: [youtube] abc123def45: Video unavailable"), "não está disponível"),
    (RuntimeError("ERROR: [generic] 'xyz' is not a valid URL"), "não é de um vídeo do YouTube"),
    (RuntimeError("Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>"), "internet"),
    (RuntimeError("CUDA failed with error out of memory"), "sem memória"),
    (subprocess.CalledProcessError(1, ["C:/bin/ffmpeg.exe", "-i", "x.mp4"]), "ler o arquivo do vídeo"),
    (FileNotFoundError(2, "No such file", "C:/videos/a.mp4"), "C:/videos/a.mp4"),
    (RuntimeError("Gemini recusou a chave."), "Gemini recusou a chave."),  # the app's own messages pass through
    (RuntimeError("ERROR: [youtube] abc123def45: Something new happened"), "Something new happened"),
])
def test_friendly_errors(exc, expected):
    msg = errors.friendly(exc)
    assert expected in msg
    assert "\x1b" not in msg and not msg.startswith("ERROR")


# ---------- process_job end to end (no real download/transcription) ----------
@pytest.fixture
def app(profile, monkeypatch):
    from app import config, translator

    gem = Fake()
    gem.lines = lambda u, s: {"lines": [{"id": r["id"], "variants": [f"ok {r['id']}"]} for r in payload(u)]}
    monkeypatch.setitem(translator.CALLS, "gemini", gem)
    monkeypatch.setattr(config, "get_secret", lambda name: "k" if name == "gemini_api_key" else "")
    api = Api()
    events, tasks = [], {}
    api._emit = lambda *a: events.append(a)
    api._push = lambda task, kind, payload: tasks.setdefault(task, []).append((kind, payload))

    def run_now(fn, *args):  # the background thread, run inline
        try:
            api._push("t", "done", fn(*args, progress=lambda m, frac=None: None))
        except Exception as e:  # noqa: BLE001
            api._push("t", "error", errors.friendly(e))
        return "t"
    api._bg = run_now
    cid = db.save_creator({"name": "Ana", "cps": {"en": 15}})
    jid = api.create_job(cid, "", "https://www.youtube.com/watch?v=abc", "", ["en"])
    return api, jid, events, tasks


def fake_download(url, out_dir, progress):
    progress("Baixando o vídeo… 50%", 0.5)
    (out_dir / "video.mp4").write_bytes(b"x")
    return {"path": str(out_dir / "video.mp4"), "title": "Meu vídeo"}


def fake_transcribe(path, work_dir, progress):
    progress("Transcrevendo… 100%", 1.0)
    words = [(0.0, 1.0, " Olá"), (1.0, 2.0, " pessoal.")]
    return transcribe.group_words(words), words


def test_process_job_reports_progress_and_finishes(app, monkeypatch):
    api, jid, events, tasks = app
    monkeypatch.setattr(media, "download_video", fake_download)
    monkeypatch.setattr(transcribe, "transcribe", fake_transcribe)
    api.process_job(jid)
    assert tasks["t"][-1][0] == "done"
    preps = [e[2] for e in events if e[0] == "prep" and e[1] == jid]
    stages = [p["stage"] for p in preps if p]
    assert stages.index("download") < stages.index("transcribe") < stages.index("translate")
    assert preps[-1] is None  # finished: the bar goes away
    job = db.get_job(jid)
    assert job["status"] == "em revisão" and job["title"] == "Meu vídeo" and job["error"] == ""
    assert api.list_jobs()[0]["prep"] is None


def test_process_job_failure_is_kept_on_the_video(app, monkeypatch):
    api, jid, events, tasks = app

    def broken(url, out_dir, progress):
        raise ModuleNotFoundError("No module named 'yt_dlp'", name="yt_dlp")
    monkeypatch.setattr(media, "download_video", broken)
    api.process_job(jid)
    kind, msg = tasks["t"][-1]
    assert kind == "error" and "instalador" in msg and "No module" not in msg
    job = db.get_job(jid)
    assert job["status"] == "falhou" and job["error"] == msg
    failed = [e[2] for e in events if e[0] == "prep" and e[2] and e[2]["stage"] == "erro"]
    assert failed and failed[-1]["error"] == msg
    listed = api.list_jobs()[0]
    assert listed["status"] == "falhou" and listed["error"] == msg and listed["prep"] is None

    # trying again clears the error and, once it works, does not transcribe twice
    monkeypatch.setattr(media, "download_video", fake_download)
    monkeypatch.setattr(transcribe, "transcribe", fake_transcribe)
    api.process_job(jid)
    assert db.get_job(jid)["error"] == "" and db.get_job(jid)["status"] == "em revisão"
    events.clear()
    monkeypatch.setattr(transcribe, "transcribe", lambda *a: pytest.fail("transcribed again"))
    api.process_job(jid)
    assert [p["stage"] for _, _, p in [e for e in events if e[0] == "prep"] if p] == ["", "translate"]


def test_a_broken_screen_never_stops_the_work(profile):
    """A JS error in the page (e.g. the video screen was closed) must not abort the translation reporting to it."""
    class Window:
        def evaluate_js(self, code):
            raise RuntimeError("{'name': 'TypeError', 'message': \"Cannot set properties of null\"}")

    api = Api()
    api._window = Window()
    api._emit("translated", 1, "sv", {"1": "Hej"}, {"1": "Olá"})  # does not raise
    api._push("t", "progress", "Traduzindo 3/72…")


def test_process_job_refuses_to_run_twice(app):
    api, jid, _, _ = app
    api._prep[jid] = {"stage": "download"}
    with pytest.raises(RuntimeError, match="já está sendo preparado"):
        api.process_job(jid)
