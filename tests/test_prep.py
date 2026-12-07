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
    stages = [p["stage"] for _, _, p in [e for e in events if e[0] == "prep"] if p]
    assert set(stages) == {"", "translate"} and stages[-1] == "translate"  # waiting in line, then straight to translating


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
    api._queue.append(jid)
    with pytest.raises(RuntimeError, match="já está na fila"):
        api.process_job(jid)


# ---------------------------------------------------------------- queue: one at a time, pause, cancel, front
def threaded(api):
    """Real background threads (the queue needs them); returns {task: [(kind, payload)]}."""
    import threading

    tasks, done = {}, {}

    def bg(fn, *args):
        task = f"t{len(done)}"
        done[task] = threading.Event()

        def run():
            try:
                tasks.setdefault(task, []).append(("done", fn(*args, progress=lambda m, frac=None: None)))
            except Exception as e:  # noqa: BLE001
                tasks.setdefault(task, []).append(("error", str(e)))
            done[task].set()
        threading.Thread(target=run, daemon=True).start()
        return task
    api._bg = bg
    return tasks, done


def test_videos_are_prepared_one_at_a_time_in_order(app, monkeypatch):
    import threading

    api, first, _, _ = app
    tasks, done = threaded(api)
    gate, order = threading.Event(), []

    def download(url, out_dir, progress):
        order.append(url)
        if len(order) == 1:
            gate.wait(5)  # the first video holds the line
        return fake_download(url, out_dir, progress)
    monkeypatch.setattr(media, "download_video", download)
    monkeypatch.setattr(transcribe, "transcribe", fake_transcribe)
    cid = db.list_creators()[0]["id"]
    second = api.create_job(cid, "", "https://youtu.be/2", "", ["en"])
    third = api.create_job(cid, "", "https://youtu.be/3", "", ["en"])
    t1, t2, t3 = api.process_job(first), api.process_job(second), api.process_job(third)
    for _ in range(50):
        if api._prep.get(third, {}).get("queue") == 2:
            break
        __import__("time").sleep(0.05)
    assert api._active == {first} and api._prep[third]["queue"] == 2
    assert api.prioritize_job(third)  # the third one jumps ahead of the second
    assert api._prep[third]["queue"] == 1 and api._prep[second]["queue"] == 2
    gate.set()
    for t in (t1, t2, t3):
        assert done[t].wait(5)
    assert order == ["https://www.youtube.com/watch?v=abc", "https://youtu.be/3", "https://youtu.be/2"]
    assert all(tasks[t][-1][0] == "done" for t in (t1, t2, t3))
    assert not api._queue and not api._active


def test_pause_a_running_video_and_resume_it(app, monkeypatch):
    import threading

    api, jid, _, _ = app
    tasks, done = threaded(api)
    started = threading.Event()

    def transcribing(path, work_dir, progress):
        started.set()
        for _ in range(200):  # progress keeps coming, like Whisper's segments
            progress("Transcrevendo…", 0.1)
            __import__("time").sleep(0.01)
        return fake_transcribe(path, work_dir, progress)
    monkeypatch.setattr(media, "download_video", fake_download)
    monkeypatch.setattr(transcribe, "transcribe", transcribing)
    t = api.process_job(jid)
    assert started.wait(5)
    assert api.stop_job(jid, "pausado")
    assert done[t].wait(5)
    assert tasks[t][-1] == ("done", {"stopped": "pausado"})
    job = db.get_job(jid)
    assert job["status"] == "pausado" and job["error"] == "" and jid not in api._prep and not api._queue
    assert db.get_job(jid)["video_path"]  # the download is kept
    monkeypatch.setattr(transcribe, "transcribe", fake_transcribe)
    t = api.process_job(jid)  # ▶ Retomar
    assert done[t].wait(5) and tasks[t][-1][1]["paragraphs"] == 1
    assert db.get_job(jid)["status"] == "em revisão"
    assert not api.stop_job(jid)  # nothing to stop any more


def test_cancel_a_waiting_video(app, monkeypatch):
    import threading

    api, first, _, _ = app
    tasks, done = threaded(api)
    gate = threading.Event()
    monkeypatch.setattr(media, "download_video", lambda u, d, p: (gate.wait(5), fake_download(u, d, p))[1])
    monkeypatch.setattr(transcribe, "transcribe", fake_transcribe)
    second = api.create_job(db.list_creators()[0]["id"], "", "https://youtu.be/2", "", ["en"])
    t1, t2 = api.process_job(first), api.process_job(second)
    assert api.stop_job(second, "cancelado")
    assert done[t2].wait(5) and tasks[t2][-1] == ("done", {"stopped": "cancelado"})
    assert db.get_job(second)["status"] == "cancelado"
    gate.set()
    assert done[t1].wait(5) and tasks[t1][-1][0] == "done"


def test_redo_translates_everything_again_with_the_current_settings(app, monkeypatch):
    api, jid, _, tasks = app
    monkeypatch.setattr(media, "download_video", fake_download)
    monkeypatch.setattr(transcribe, "transcribe", fake_transcribe)
    api.process_job(jid)
    api.set_part_done(jid, "en:1", True)
    assert db.get_job(jid)["translations"]["en"] and db.get_job(jid)["script_pasted"] == 0

    monkeypatch.setattr(transcribe, "transcribe", lambda *a: pytest.fail("only the translation was asked"))
    api.redo_job(jid, "translate")
    job = db.get_job(jid)
    assert tasks["t"][-1][0] == "done" and job["parts_done"] == {} and job["translations"]["en"]["1"]

    transcribed = []
    monkeypatch.setattr(transcribe, "transcribe", lambda *a: (transcribed.append(1), fake_transcribe(*a))[1])
    api.save_script(jid, ["texto que ela mudou"])
    api.redo_job(jid, "transcribe")  # the Portuguese goes back to what the audio says
    assert transcribed and db.get_job(jid)["segments"][0]["text"] == "Olá pessoal."

    api.save_script(jid, ["meu texto"])
    api.redo_job(jid, "retime")  # transcribed again, her text kept
    assert len(transcribed) == 2 and db.get_job(jid)["segments"][0]["text"] == "meu texto"


def test_redo_needs_a_video_to_transcribe(app):
    api, _, _, _ = app
    jid = api.create_job(db.list_creators()[0]["id"], "", "", "só roteiro", ["en"])
    assert db.get_job(jid)["script_pasted"] == 1
    with pytest.raises(RuntimeError, match="só tem roteiro"):
        api.redo_job(jid, "transcribe")
