"""Methods exposed to the web UI as window.pywebview.api.*

Long jobs run in a background thread; progress and completion are pushed to the page with
window.evaluate_js -> window.onTask(taskId, kind, payload). Partial translations are pushed with
window.onEvent("translated", jobId, lang, {id: text}, {id: portuguese_used}).
"""
import base64
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from datetime import date
from pathlib import Path

from . import align, auth, avatars, config, db, diag, dub, errors, leads, mailer, media, premiere, script_tools, transcribe, translator, updater
from .languages import default_cps, names
from .version import VERSION


def _safe(name):
    return re.sub(r"[^\w\- ]", "_", name)[:60].strip() or "video"


class Prep:
    """Progress of preparing one video (download -> transcription -> translation) as one percentage for the UI.

    Each stage gets a share of the bar; within a stage, `progress(message, frac)` moves it (frac 0..1, or None
    when the step has no measure, e.g. loading the Whisper model). The translation reports "n/total" in its
    messages, which is read here so translator.py keeps its one-argument progress."""
    WEIGHTS = {"download": 30, "transcribe": 50, "translate": 20}
    LABELS = {"download": "Baixando o vídeo", "transcribe": "Transcrevendo o áudio",
              "translate": "Adaptando a tradução"}

    def __init__(self, stages, push, now=None):
        self._now = now or time.monotonic
        total = sum(self.WEIGHTS[s] for s in stages) or 1
        self.span, acc = {}, 0.0
        for s in stages:
            self.span[s] = (acc, self.WEIGHTS[s] / total * 100)
            acc += self.WEIGHTS[s] / total * 100
        self.stages, self.push, self._sent, self._part = list(stages), push, 0.0, (0, 1)
        self.state = {"stage": "", "label": "Na fila", "step": 0, "steps": len(stages), "pct": 0,
                      "detail": "", "waiting": True, "error": ""}

    def stage(self, name, part=(0, 1)):
        """Start a stage (part = (i, n): the i-th of n languages inside the translation stage)."""
        self._part = part
        start, width = self.span.get(name, (self.state["pct"], 0))
        self.state.update(stage=name, label=self.LABELS[name], step=self.stages.index(name) + 1 if name in self.stages else 0,
                          detail="", waiting=True, pct=max(self.state["pct"], round(start + width * part[0] / part[1])))
        self._send(force=True)

    def __call__(self, msg, frac=None):
        if frac is None and self.state["stage"] == "translate":
            m = re.search(r"(\d+)/(\d+)", msg)
            frac = int(m[1]) / max(1, int(m[2])) if m else None
        if frac is not None:
            start, width = self.span.get(self.state["stage"], (0, 0))
            i, n = self._part
            pct = round(start + width * (i + max(0.0, min(1.0, frac))) / n)
            self.state["pct"] = max(self.state["pct"], min(99, pct))
        self.state.update(detail=msg, waiting=frac is None)
        self._send()

    def fail(self, message):
        self.state.update(stage="erro", label="Não deu para preparar o vídeo", error=message, waiting=False)
        self._send(force=True)

    def _send(self, force=False):
        t = self._now()
        if force or t - self._sent >= 0.25:  # evaluate_js is slow: at most 4 updates a second
            self._sent = t
            self.push(dict(self.state))


def _set_clipboard(text: str):
    """Unicode-safe Windows clipboard (WebView clipboard access isn't guaranteed)."""
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    data = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(10):
        if u32.OpenClipboard(None):
            break
        k32.Sleep(20)
    else:
        raise RuntimeError("Área de transferência ocupada; tente de novo.")
    try:
        u32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0042, len(data))  # GMEM_MOVEABLE | GMEM_ZEROINIT
        ptr = k32.GlobalLock(h)
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(h)
        u32.SetClipboardData(13, h)  # CF_UNICODETEXT
    finally:
        u32.CloseClipboard()


class Stopped(Exception):
    """She paused or cancelled a video while it was waiting or being prepared."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind  # "pausado" | "cancelado"


class Api:
    PREP_AT_ONCE = 1  # videos prepared at the same time: transcriptions share the GPU, so one at a time is fastest

    def __init__(self):
        self._window = None  # pywebview window, or server.Shell when the Rust (Tauri) window hosts the page
        self._out = None  # server mode: sends a push to the page as JSON instead of running JS in it
        self._lock = threading.RLock()  # serialises read-modify-write of a job (UI edits vs. translation thread)
        self._avatar_tried = set()  # (table, id) already looked up this run, found or not
        self._prep = {}  # job id -> Prep.state of the videos being prepared now (gone when it finishes or fails)
        # preparation queue: videos wait their turn in order; she can pause, cancel or move one to the front
        self._queue = []          # job ids waiting or running, in order
        self._active = set()      # job ids being prepared right now
        self._stop = {}           # job id -> "pausado" | "cancelado" asked for
        self._qcond = threading.Condition()
        diag.install()

    # ---------------- infra ----------------
    def _js(self, code):
        """Run code in the page. A failure there (e.g. a screen that is no longer open) is only logged: it must
        never stop the download, transcription or translation that is reporting to the page."""
        if self._window:
            try:
                self._window.evaluate_js(code)
            except Exception:  # noqa: BLE001 - webview.errors.JavascriptException and window already closed
                traceback.print_exc()

    def _push(self, task, kind, payload):
        if self._out:
            return self._out({"type": "task", "args": [task, kind, payload]})
        self._js(f"window.onTask({json.dumps(task)}, {json.dumps(kind)}, {json.dumps(payload, ensure_ascii=False, default=str)})")

    def _emit(self, name, *args):
        if self._out:
            return self._out({"type": "event", "args": [name, *args]})
        self._js(f"window.onEvent && window.onEvent({json.dumps(name)}, ...{json.dumps(list(args), ensure_ascii=False)})")

    def _bg(self, fn, *args):
        task = uuid.uuid4().hex[:8]

        def runner():
            try:
                result = fn(*args, progress=lambda m, frac=None: self._push(task, "progress", m))
                self._push(task, "done", result)
            except Exception as e:  # noqa: BLE001 - surface every failure in the UI
                traceback.print_exc()
                self._push(task, "error", errors.friendly(e))

        threading.Thread(target=runner, daemon=True).start()
        return task

    def _job_dir(self, job):
        found = sorted(config.PROJECTS_DIR.glob(f"{job['id']:04d}_*"))
        if found:
            return found[0]
        d = config.PROJECTS_DIR / f"{job['id']:04d}_{_safe(job['title'])}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _words(self, job):
        f = self._job_dir(job) / "words.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    def pick_files(self, kind="video", multiple=False):
        types = {
            "video": ("Vídeos (*.mp4;*.mov;*.mkv;*.webm)",),
            "audio": ("Áudios (*.mp3;*.wav;*.m4a;*.aac;*.ogg;*.flac;*.opus)",),
            "docx": ("Roteiro (*.docx;*.txt)",),
            "any": ("Todos os arquivos (*.*)",),
        }[kind]
        if hasattr(self._window, "pick_files"):  # Rust window
            return self._window.pick_files(types, multiple)
        import webview

        res = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=multiple, file_types=types)
        return list(res or [])

    def read_script_file(self, path):
        if path.lower().endswith(".docx"):
            return transcribe.read_docx_text(path)
        return Path(path).read_text(encoding="utf-8", errors="replace")

    def open_path(self, path):
        os.startfile(path)  # noqa: S606 - opens a local file/folder produced by the app
        return True

    def open_url(self, url):
        if url.startswith("https://"):
            webbrowser.open(url)
        return True

    def copy_text(self, text):
        _set_clipboard(text)
        return True

    def clip_audio(self, jid, start, end):
        """Original Portuguese audio of a time range, as a data URI for the <audio> player."""
        job = db.get_job(jid)
        if not job["video_path"]:
            raise RuntimeError("Este roteiro ainda não tem vídeo.")
        cache = self._job_dir(job) / "trechos"
        cache.mkdir(exist_ok=True)
        out = cache / f"{start:.2f}_{end:.2f}.mp3"
        if not out.exists():
            media.run([media._bin("ffmpeg"), "-y", "-v", "error", "-ss", f"{max(0, start - 0.15):.2f}",
                       "-to", f"{end + 0.25:.2f}", "-i", job["video_path"], "-vn", "-ac", "1", "-b:a", "96k", str(out)])
        return "data:audio/mpeg;base64," + base64.b64encode(out.read_bytes()).decode()

    # ---------------- login ----------------
    def auth_status(self):
        """First call restores the saved session (or unlocks the app when login isn't configured)."""
        if not getattr(self, "_auth_ready", False):
            self._auth_ready = True
            return auth.init()
        return auth.status()

    def login(self, provider):
        return self._bg(lambda progress: auth.login_oauth(provider, progress))

    def login_email(self, email):
        return self._bg(lambda progress: auth.email_start(email, progress))

    def login_email_code(self, email, code):
        return auth.email_code(email, code)

    def login_cancel(self):
        return auth.cancel()

    def logout(self):
        return auth.logout()

    # ---------------- settings ----------------
    def get_settings(self):
        return {"settings": config.load_settings(), "secrets": config.secrets_status(),
                "languages": names(), "default_cps": {k: default_cps(k) for k in names()},
                "engine": translator.engine_label(), "data_dir": str(config.DATA_DIR), "version": VERSION}

    def save_settings(self, settings, secrets):
        config.save_settings(settings)
        for k, v in (secrets or {}).items():
            if v:
                config.set_secret(k, v)
        return self.get_settings()

    def test_translation(self):
        return translator.test()

    # ---------------- diagnóstico ----------------
    def diagnostics(self, page_log=None):
        """Text for the Diagnóstico button (app/diag.py): version, setup, queue and the last errors."""
        window = "Rust (Tauri)" if hasattr(self._window, "restart") else ("pywebview" if self._window else "?")
        queue = self.queue_info()
        return diag.report(page_log, extra={
            "Janela": window,
            "Fila de preparo": ", ".join(f"vídeo {q}" for q in queue.get("queue", [])) or "vazia",
            "Logado": "sim" if config.PROFILE else "não"})

    # ---------------- updates ----------------
    def check_update(self):
        return updater.check()

    def install_update(self):
        return self._bg(lambda progress: updater.install(progress))

    def restart(self):
        """Reopen the app (loads the update just installed) and close this window."""
        if hasattr(self._window, "restart"):  # Rust window: it relaunches itself and this backend
            self._window.restart()
            return True
        args = [sys.executable] + (sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv)
        subprocess.Popen(args, close_fds=True)  # noqa: S603 - relaunches this same program
        threading.Timer(0.3, lambda: self._window.destroy()).start()
        return True

    # ---------------- creators ----------------
    def list_creators(self):
        return db.list_creators()

    def channel_avatar(self, kind, row_id):
        """Look up and keep the channel photo of a YouTuber (kind "creator") or lead ("lead"). '' if not found.

        Asked by the Youtubers and Leads screens for rows that have no photo yet; each row is tried once per run."""
        table = {"creator": "creators", "lead": "leads"}[kind]
        key = (table, row_id)
        if key in self._avatar_tried:
            return ""
        self._avatar_tried.add(key)
        row = db.get_creator(row_id) if table == "creators" else next((r for r in db.list_leads() if r["id"] == row_id), None)
        if not row:
            return ""
        if table == "creators":  # no channel link saved: the channel of their latest YouTube video
            videos = [j["source_url"] for j in db.list_jobs() if j.get("creator_id") == row_id
                      and avatars.is_video(j.get("source_url") or "")]
            link = row.get("channel_url") or (videos[0] if videos else "")
        else:
            link = row.get("url") or row.get("channel_id")
        url = avatars.find(link)
        if url:
            db.set_avatar(table, row_id, url)
        return url

    def save_creator(self, data):
        old = db.get_creator(data["id"]) if data.get("id") else None
        data.setdefault("cps", (old or {}).get("cps", {}))
        return db.save_creator(data)

    def delete_creator(self, cid):
        db.delete_creator(cid)
        return True

    def set_cps(self, cid, lang, cps):
        db.set_creator_cps(cid, lang, float(cps))
        return True

    # ---------------- jobs ----------------
    BUSY = ("na fila", "baixando vídeo", "transcrevendo", "traduzindo")

    def _interrupted(self, job):
        """A video left mid-preparation when the app closed shows as paused: ▶ Retomar goes on from where it stopped
        (translated paragraphs and a finished transcription are kept; they are not asked of the API again)."""
        if job and job.get("status") in self.BUSY and job["id"] not in self._queue:
            db.update_job(job["id"], status="pausado")
            job["status"] = "pausado"
        return job

    def list_jobs(self):
        jobs = db.list_jobs()
        for j in jobs:
            self._interrupted(j)
            j["prep"] = self._prep.get(j["id"])  # None: not being prepared in this session
        return jobs

    def get_job(self, jid):
        job = self._interrupted(db.get_job(jid))
        job["prep"] = self._prep.get(jid)
        job["slots"] = script_tools.slots(job["segments"])
        job["engine"] = translator.engine_label()
        return job

    def create_job(self, creator_id, title, source, script, languages):
        """source: YouTube link, local video path or ''. script: pasted/imported Portuguese text (optional)."""
        source = (source or "").strip().strip('"')
        url = source if source.startswith("http") else ""
        path = "" if url else source
        title = (title or "").strip() or (Path(path).stem if path else "")
        jid = db.create_job(creator_id, title or ("Vídeo do YouTube" if url else "Roteiro"), path, url)
        segs = [{"id": i + 1, "start": None, "end": None, "text": t} for i, t in enumerate(align.split_paragraphs(script))]
        creator = db.get_creator(creator_id) or {}
        segs, _ = script_tools.apply_glossary(segs, creator.get("glossary", ""))
        db.update_job(jid, segments=segs, translations={lang: {} for lang in languages}, script_pasted=1 if segs else 0,
                      status="na fila", parts_done={}, tr_src={}, tr_notes={}, bible={})
        return jid

    def attach_source(self, jid, source):
        """Add a video (link or file) to a job that only had the script."""
        source = (source or "").strip().strip('"')
        if source.startswith("http"):
            db.update_job(jid, source_url=source, video_path="")
        else:
            db.update_job(jid, video_path=source)
        (self._job_dir(db.get_job(jid)) / "words.json").unlink(missing_ok=True)  # the new video is transcribed again
        return True

    def _transcribed(self, job):
        """Already transcribed and fitted to the time (a retry after a failed translation skips it)."""
        segs = job["segments"]
        return bool(segs) and all(s.get("start") is not None for s in segs) and \
            (self._job_dir(job) / "words.json").exists()

    def process_job(self, jid):
        """Download (link) -> transcribe -> fit her script to the video's timing -> adapt every language.

        Progress goes to the page as onEvent("prep", jid, Prep.state) and is in list_jobs/get_job as "prep".
        A failure is kept on the job (status "falhou" + error), so it still shows after the app is reopened."""
        with self._qcond:
            if jid in self._queue:
                raise RuntimeError("Esse vídeo já está na fila de preparo.")
            self._queue.append(jid)
            self._stop.pop(jid, None)
        job = db.get_job(jid)
        download = bool(job["source_url"] and not job["video_path"])
        stages = (["download"] if download else []) + \
            (["transcribe"] if (download or job["video_path"]) and not self._transcribed(job) else []) + ["translate"]

        def push(state):
            self._prep[jid] = state
            self._emit("prep", jid, state)

        prep = Prep(stages, push)
        db.update_job(jid, error="", status="na fila")
        push(dict(prep.state))
        self._queue_changed()

        def work(progress):
            def report(msg, frac=None):
                if self._stop.get(jid):
                    raise Stopped(self._stop[jid])  # checked on every progress step: stops within seconds
                prep(msg, frac)
                progress(msg)
            try:
                self._wait_turn(jid, prep)
                res = steps(report)
            except Exception as e:
                kind = self._stop.get(jid)
                if kind:  # paused or cancelled (whatever the exception it surfaced as, e.g. inside yt-dlp)
                    db.update_job(jid, status=kind, error="")
                    self._prep.pop(jid, None)
                    self._emit("prep", jid, None)
                    return {"stopped": kind}
                msg = errors.friendly(e)
                db.update_job(jid, status="falhou", error=msg)
                prep.fail(msg)
                self._prep.pop(jid, None)
                raise
            finally:
                with self._qcond:
                    self._active.discard(jid)
                    if jid in self._queue:
                        self._queue.remove(jid)
                    self._stop.pop(jid, None)
                    self._qcond.notify_all()
                self._queue_changed()
            self._prep.pop(jid, None)
            self._emit("prep", jid, None)
            return res

        def steps(progress):
            job = db.get_job(jid)
            creator = db.get_creator(job["creator_id"]) or {}
            d = self._job_dir(job)
            if "download" in stages:
                db.update_job(jid, status="baixando vídeo")
                prep.stage("download")
                r = media.download_video(job["source_url"], d, progress)
                fields = {"video_path": r["path"]}
                if job["title"] == "Vídeo do YouTube":
                    fields["title"] = r["title"]
                db.update_job(jid, **fields)
                job = db.get_job(jid)
            fixes = 0
            if "transcribe" in stages:
                db.update_job(jid, status="transcrevendo")
                prep.stage("transcribe")
                paras, words = transcribe.transcribe(job["video_path"], d, progress)
                (d / "words.json").write_text(json.dumps(words), encoding="utf-8")
                with self._lock:
                    job = db.get_job(jid)
                    if job["segments"]:  # her script wins; the video gives the timing
                        progress("Encaixando o roteiro no tempo do vídeo…")
                        spans = align.align([s["text"] for s in job["segments"]], words)
                        segs = [{**s, "start": a, "end": b} for s, (a, b) in zip(job["segments"], spans)]
                    else:
                        segs, fixes = script_tools.apply_glossary(paras, creator.get("glossary", ""))
                    db.update_job(jid, segments=segs, **({} if job["segments"] else {"script_pasted": 0}))
            job = db.get_job(jid)
            if not job["segments"]:
                raise RuntimeError("Nada para traduzir: cole o roteiro ou informe o vídeo.")
            warns = []
            langs = list(job["translations"])
            for i, lang in enumerate(langs):
                db.update_job(jid, status="traduzindo")
                prep.stage("translate", (i, len(langs)))
                try:
                    r = self._translate(jid, lang, None, False, progress)
                    if r["issues"]:
                        warns.append(f"{names().get(lang, lang)}: {r['issues']} parágrafo(s) com aviso (⚠ na tela)")
                    if r["warning"]:
                        warns.append(r["warning"])
                except Exception as e:  # noqa: BLE001 - the script is ready even if translation failed
                    if self._stop.get(jid):
                        raise
                    warns.append(f"Tradução para {names().get(lang, lang)} não concluída: {errors.friendly(e)}")
            warn = " · ".join(warns)
            db.update_job(jid, status="em revisão")
            return {"paragraphs": len(job["segments"]), "glossary_fixes": fixes, "warning": warn}
        return self._bg(work)

    # ---------------- preparation queue ----------------
    def _wait_turn(self, jid, prep):
        """Block until this video is first in line (skipping the ones running) and a slot is free."""
        with self._qcond:
            while True:
                if self._stop.get(jid):
                    raise Stopped(self._stop[jid])
                waiting = [j for j in self._queue if j not in self._active]
                if len(self._active) < self.PREP_AT_ONCE and waiting and waiting[0] == jid:
                    self._active.add(jid)
                    break
                self._qcond.wait(1.0)
        self._queue_changed()

    def _queue_changed(self):
        """Tell every waiting video its place in line (the bar shows "Na fila · 2º")."""
        with self._qcond:
            waiting = [j for j in self._queue if j not in self._active]
        for pos, j in enumerate(waiting, 1):
            st = self._prep.get(j)
            if st and st.get("waiting") and not st.get("stage"):
                st = {**st, "label": "Na fila", "detail": f"{pos}º na fila: começa quando o vídeo da frente terminar",
                      "queue": pos}
                self._prep[j] = st
                self._emit("prep", j, st)

    def queue_info(self):
        with self._qcond:
            return {"queue": list(self._queue), "active": sorted(self._active)}

    def stop_job(self, jid, kind="pausado"):
        """Pause or cancel a video that is waiting or being prepared. What was already done is kept: a paused
        download continues where it stopped; a transcription starts over; translated paragraphs stay."""
        if kind not in ("pausado", "cancelado"):
            raise ValueError(kind)
        with self._qcond:
            if jid not in self._queue:
                return False
            self._stop[jid] = kind
            self._qcond.notify_all()
        return True

    def prioritize_job(self, jid):
        """Move a waiting video to the front of the line (it starts as soon as the current one ends)."""
        with self._qcond:
            if jid not in self._queue or jid in self._active:
                return False
            self._queue.remove(jid)
            first = next((i for i, j in enumerate(self._queue) if j not in self._active), len(self._queue))
            self._queue.insert(first, jid)
            self._qcond.notify_all()
        self._queue_changed()
        return True

    def redo_job(self, jid, mode="translate"):
        """Do a video again with the current settings (engine, Whisper model...).
        mode: "translate" = translate every language again; "retime" = transcribe again keeping her Portuguese
        (re-fits it to the time); "transcribe" = transcribe again and use the new transcription as the Portuguese.
        Translations, "pronto" marks, warnings and the video guide are cleared, then the video joins the queue."""
        if mode not in ("translate", "retime", "transcribe"):
            raise ValueError(mode)
        with self._qcond:
            if jid in self._queue:
                raise RuntimeError("Espere o preparo atual terminar (ou pause) antes de refazer.")
        with self._lock:
            job = db.get_job(jid)
            if mode != "translate":
                if not (job["video_path"] or job["source_url"]):
                    raise RuntimeError("Este vídeo só tem roteiro: não há áudio para transcrever de novo.")
                (self._job_dir(job) / "words.json").unlink(missing_ok=True)
            fields = {"translations": {lang: {} for lang in job["translations"]}, "tr_src": {}, "tr_notes": {},
                      "bible": {}, "parts_done": {}, "error": ""}
            if mode == "transcribe":
                fields.update(segments=[], script_pasted=0)
            db.update_job(jid, **fields)
        return self.process_job(jid)

    def save_script(self, jid, texts):
        """Full Portuguese script as a list of paragraphs. Keeps ids/translations of surviving paragraphs."""
        with self._lock:
            job = db.get_job(jid)
            segs = align.restructure(job["segments"], [t.strip() for t in texts if t.strip()], self._words(job))
            alive = {str(s["id"]) for s in segs}
            tr = {lang: {k: v for k, v in m.items() if k in alive} for lang, m in job["translations"].items()}
            src = {lang: {k: v for k, v in m.items() if k in alive} for lang, m in job["tr_src"].items()}
            done = {k: v for k, v in job["parts_done"].items() if k.split(":")[-1] in alive}
            notes = {lang: {k: v for k, v in m.items() if k in alive} for lang, m in job["tr_notes"].items()}
            dubs = {lang: {k: v for k, v in m.items() if k in alive} for lang, m in (job["dubs"] or {}).items()}
            db.update_job(jid, segments=segs, translations=tr, tr_src=src, parts_done=done, tr_notes=notes, dubs=dubs)
        return {"segments": segs, "slots": script_tools.slots(segs), "translations": tr, "tr_src": src,
                "parts_done": done, "tr_notes": notes, "dubs": dubs}

    def apply_glossary(self, jid):
        with self._lock:
            job = db.get_job(jid)
            creator = db.get_creator(job["creator_id"]) or {}
            segs, n = script_tools.apply_glossary(job["segments"], creator.get("glossary", ""))
            db.update_job(jid, segments=segs)
        return n

    def set_part_done(self, jid, key, done):
        with self._lock:
            job = db.get_job(jid)
            parts = job["parts_done"]
            parts[key] = bool(done)
            db.update_job(jid, parts_done=parts)
        return parts

    def set_status(self, jid, status):
        db.update_job(jid, status=status)
        return True

    # translations: {lang: {"<id>": text}}; tr_src: {lang: {"<id>": portuguese it was made from}}
    def save_translations(self, jid, lang, texts):
        """Her own edits on the translated side: accepted as matching the current Portuguese."""
        with self._lock:
            job = db.get_job(jid)
            pt = {str(s["id"]): s["text"] for s in job["segments"]}
            job["translations"].setdefault(lang, {}).update({str(k): v for k, v in texts.items()})
            src = job["tr_src"].setdefault(lang, {})
            notes = job["tr_notes"].setdefault(lang, {})
            for k in texts:
                if str(k) in pt:
                    src[str(k)] = pt[str(k)]
                notes.pop(str(k), None)  # she took care of it
            db.update_job(jid, translations=job["translations"], tr_src=job["tr_src"], tr_notes=job["tr_notes"])
        return True

    def remove_language(self, jid, lang):
        with self._lock:
            job = db.get_job(jid)
            for col in ("translations", "tr_src", "tr_notes", "bible", "dubs"):
                job[col].pop(lang, None)
            done = {k: v for k, v in job["parts_done"].items() if not k.startswith(lang + ":")}
            db.update_job(jid, translations=job["translations"], tr_src=job["tr_src"], tr_notes=job["tr_notes"],
                          bible=job["bible"], parts_done=done, dubs=job["dubs"])
        return True

    def _bible(self, jid, job, lang, creator, script, progress):
        """Video guide for this language, made once per script version (translator.build_bible)."""
        engine = translator.engine_name()
        if engine not in translator.ENGINES:
            return {}
        key = translator.bible_key(script, lang, creator, engine)
        cached = job["bible"].get(lang) or {}
        if cached.get("key") == key:
            return cached.get("data") or {}
        progress(f"Preparando o guia do vídeo para {names().get(lang, lang)} (termos, gírias e tom)…")
        data = translator.build_bible(script, lang, creator, engine)
        if data:
            with self._lock:
                j = db.get_job(jid)
                j["bible"][lang] = {"key": key, "data": data}
                db.update_job(jid, bible=j["bible"])
        return data

    def _translate(self, jid, lang, ids, force, progress):
        job = db.get_job(jid)
        creator = db.get_creator(job["creator_id"]) or {}
        sl = script_tools.slots(job["segments"])
        cps = script_tools.cps_for(creator, lang)
        tr = job["translations"].get(lang, {})
        src = job["tr_src"].get(lang, {})
        want = set(ids) if ids is not None else None
        items, context = [], {}
        for s in job["segments"]:
            k = str(s["id"])
            if want is not None:
                pick = s["id"] in want
            else:
                pick = force or (not job["parts_done"].get(f"{lang}:{k}")
                                 and not (tr.get(k, "").strip() and src.get(k) == s["text"]))
            if pick and s["text"].strip():
                slot = sl[s["id"]]
                items.append({"id": s["id"], "text": s["text"], "ideal": slot["ideal"], "max": slot["max"]})
            elif tr.get(k, "").strip() and src.get(k) == s["text"]:
                context[k] = tr[k]  # up-to-date translations: the model keeps them consistent
        if not items:
            return {"count": 0, "issues": 0, "warning": ""}
        used = {str(i["id"]): i["text"] for i in items}
        script = [{"id": s["id"], "text": s["text"]} for s in job["segments"] if s["text"].strip()]
        bible = self._bible(jid, job, lang, creator, script, progress)

        def on_chunk(chunk):
            with self._lock:
                j = db.get_job(jid)
                if lang not in j["translations"]:
                    return
                j["translations"][lang].update(chunk)
                srcs = j["tr_src"].setdefault(lang, {})
                for k in chunk:
                    srcs[k] = used[k]
                db.update_job(jid, translations=j["translations"], tr_src=j["tr_src"])
            self._emit("translated", jid, lang, chunk, {k: used[k] for k in chunk})

        res = translator.adapt(items, lang, creator, context, progress, on_chunk, script=script, bible=bible, cps=cps)
        with self._lock:  # what still needs her eye: shown as ⚠ under each paragraph
            j = db.get_job(jid)
            if lang in j["translations"]:
                notes = j["tr_notes"].setdefault(lang, {})
                for k in used:
                    notes.pop(k, None)
                notes.update(res["issues"])
                db.update_job(jid, tr_notes=j["tr_notes"])
        self._emit("notes", jid, lang, res["issues"], list(used))
        return {"count": len(items), "issues": len(res["issues"]), "warning": res["warning"]}

    def translate(self, jid, lang, ids=None, force=False):
        """Adapt paragraphs to `lang`. ids=None: every paragraph without an up-to-date translation
        (or all of them with force=True), skipping the ones she marked as done."""
        return self._bg(lambda progress: self._translate(jid, lang, ids, force, progress))

    def export(self, jid, lang, kind):
        """kind: srt | txt | docx | premiere.  lang None = Portuguese script."""
        job = db.get_job(jid)
        creator = db.get_creator(job["creator_id"]) or {}
        if kind in ("srt", "premiere") and (not job["video_path"] or any(s.get("start") is None for s in job["segments"])):
            raise RuntimeError("Para Premiere e legenda o roteiro precisa do vídeo (botão “Adicionar vídeo”).")
        d = self._job_dir(job) / (lang or "pt-BR")
        d.mkdir(exist_ok=True)
        base = _safe(job["title"])
        lang_name = names().get(lang, "Português") if lang else "Português"
        texts = job["translations"].get(lang, {}) if lang else None
        if kind == "srt":
            path = script_tools.export_srt(job["segments"], texts, str(d / f"{base}_{lang or 'pt'}.srt"))
        elif kind == "txt":
            path = script_tools.export_txt(job["segments"], texts, str(d / f"{base}_{lang or 'pt'}.txt"), job["title"], lang_name)
        elif kind == "docx":
            path = script_tools.export_docx(job["segments"], texts, str(d / f"{base}_{lang or 'pt'}.docx"), job["title"], lang_name)
        elif kind == "premiere":
            sl = script_tools.slots(job["segments"])
            cps = script_tools.cps_for(creator, lang)
            fits = {s["id"]: script_tools.fit(texts.get(str(s["id"]), ""), sl[s["id"]], cps, lang) for s in job["segments"]}
            path = premiere.export(job, lang, lang_name, texts, fits, str(d / f"{base}_{lang}_premiere.xml"))
            script_tools.export_srt(job["segments"], texts, str(d / f"{base}_{lang}.srt"))
        else:
            raise ValueError(kind)
        return {"path": path, "folder": str(d)}

    # ---------------- Edição: ElevenLabs voices -> dubbed video ----------------
    def _voices_dir(self, job, lang):
        d = self._job_dir(job) / lang / "vozes"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _set_voice(self, jid, lang, sid, src_name, write):
        """Saves one paragraph's voice in the video's folder (the original file can be moved or deleted later)."""
        job = db.get_job(jid)
        sid = str(sid)
        d = self._voices_dir(job, lang)
        dubs = job["dubs"] or {}
        old = dubs.get(lang, {}).get(sid)
        if old:
            (d / old["file"]).unlink(missing_ok=True)
        path = write(d / f"{sid}_{uuid.uuid4().hex[:6]}")
        seconds = dub.voice_seconds(path)
        if seconds <= 0:
            path.unlink(missing_ok=True)
            raise RuntimeError(f"O áudio {src_name} está mudo (ou não é um áudio).")
        entry = {"file": path.name, "name": src_name, "seconds": seconds,
                 "text": job["translations"].get(lang, {}).get(sid, "")}  # to warn when the translation changes after it
        with self._lock:
            job = db.get_job(jid)
            dubs = job["dubs"] or {}
            dubs.setdefault(lang, {})[sid] = entry
            db.update_job(jid, dubs=dubs)
        return entry

    def _copy_voice(self, jid, lang, sid, src):
        import shutil
        src = Path(src)
        if not src.is_file():
            raise RuntimeError(f"Arquivo não encontrado: {src}")
        return self._set_voice(jid, lang, sid, src.name,
                               lambda base: Path(shutil.copyfile(src, base.with_suffix(src.suffix.lower() or ".mp3"))))

    def _missing_voices(self, job, lang, from_sid=None):
        have = (job["dubs"] or {}).get(lang, {})
        ids = [str(s["id"]) for s in job["segments"]]
        if from_sid is not None and str(from_sid) in ids:
            ids = ids[ids.index(str(from_sid)):]
        return [k for k in ids if k not in have]

    def attach_voices(self, jid, lang, paths, sid=None):
        """One file with sid: the voice of that paragraph (replaces the old one). Several files: in name order,
        to the paragraphs still without voice, from sid on (or from the first one)."""
        paths = [p for p in (paths or []) if p]
        if not paths:
            return {"assigned": 0, "left": 0}
        if sid is not None and len(paths) == 1:
            self._copy_voice(jid, lang, sid, paths[0])
            return {"assigned": 1, "left": 0}
        targets = self._missing_voices(db.get_job(jid), lang, sid)
        paths = sorted(paths, key=dub.natural_key)
        for k, p in zip(targets, paths):
            self._copy_voice(jid, lang, k, p)
        n = min(len(targets), len(paths))
        return {"assigned": n, "left": len(paths) - n}

    def split_voice(self, jid, lang, path, sid=None):
        """One audio with every paragraph still without voice, read in order: cut at the pauses between them."""
        job = db.get_job(jid)
        targets = self._missing_voices(job, lang, sid)
        if not targets:
            raise RuntimeError("Todos os parágrafos já têm áudio. Tire algum (✕) para usar um áudio inteiro.")
        pcm = media.decode_pcm(str(path))
        parts = dub.split_by_pauses(pcm, len(targets))
        name = Path(path).name
        for n, (k, part) in enumerate(zip(targets, parts), 1):
            self._set_voice(jid, lang, k, f"{name} (trecho {n})", lambda base, part=part: dub.write_wav(part, base.with_suffix(".wav")))
        return {"assigned": len(targets), "left": 0}

    def remove_voice(self, jid, lang, sid):
        with self._lock:
            job = db.get_job(jid)
            dubs = job["dubs"] or {}
            old = dubs.get(lang, {}).pop(str(sid), None)
            db.update_job(jid, dubs=dubs)
        if old:
            (self._voices_dir(job, lang) / old["file"]).unlink(missing_ok=True)
        return True

    def voice_audio(self, jid, lang, sid):
        """The paragraph's voice as a data URI for the <audio> player."""
        job = db.get_job(jid)
        entry = (job["dubs"] or {}).get(lang, {}).get(str(sid))
        if not entry:
            raise RuntimeError("Este parágrafo ainda não tem áudio.")
        f = self._voices_dir(job, lang) / entry["file"]
        mime = {".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg",
                ".flac": "audio/flac"}.get(f.suffix, "audio/mpeg")
        return f"data:{mime};base64," + base64.b64encode(f.read_bytes()).decode()

    def compile_dub(self, jid, lang):
        """Dubbed video of this language: the video cut at each paragraph, the voices on it, no original sound."""
        job = db.get_job(jid)
        if not job["video_path"] or not Path(job["video_path"]).exists():
            raise RuntimeError("Este vídeo não tem o arquivo do vídeo no PC. Use “+ adicionar vídeo” na tela do vídeo.")
        if any(s.get("start") is None for s in job["segments"]):
            raise RuntimeError("O roteiro ainda não está encaixado no tempo do vídeo (falta transcrever o vídeo).")
        have = (job["dubs"] or {}).get(lang, {})
        if not have:
            raise RuntimeError("Anexe pelo menos um áudio antes de compilar.")
        d = self._voices_dir(job, lang)
        voices = {k: d / v["file"] for k, v in have.items() if (d / v["file"]).exists()}
        tr = job["translations"].get(lang, {})
        texts = {k: (have[k].get("text") or tr.get(k, "")) for k in voices}  # what the voice says (text when attached)
        st = config.load_settings()

        def num(key, default, lo, hi):
            try:
                return max(lo, min(float(st.get(key, default)), hi))
            except (TypeError, ValueError):
                return default
        captions = st.get("dub_captions") if st.get("dub_captions") in dub.STYLES else ""
        music = (st.get("dub_music") or "").strip() or None
        if music and not Path(music).is_file():
            raise RuntimeError(f"A música de fundo não foi encontrada: {Path(music).name}. Escolha outra ou tire a música.")
        vertical = st.get("dub_format") == "vertical"
        out = self._job_dir(job) / lang / f"{_safe(job['title'])}_{lang}_dublado{'_vertical' if vertical else ''}.mp4"

        def run(progress):
            res = dub.compile_video(job["video_path"], job["segments"], voices, out, self._job_dir(job) / lang / "compilando",
                                    num("dub_max_speed", dub.MAX_SPEED, 0.0, 0.5), progress, texts=texts,
                                    captions=captions, music=music, music_db=num("dub_music_db", -14.0, -40.0, 0.0),
                                    tighten=num("dub_tighten", 0.0, 0.0, 30.0), vertical=vertical)
            res["folder"] = str(out.parent)
            res["missing"] = len(job["segments"]) - len(voices)
            stale = sum(1 for k in voices if have[k].get("text") and tr.get(k, "").strip()
                        and have[k]["text"].strip() != tr[k].strip())
            if stale:
                res["checks"].append({"ok": False, "text": f"{stale} áudio(s) foram gerados antes da última mudança na "
                                                           "tradução (a legenda segue o que a voz diz)"})
            if res["missing"]:
                res["checks"].append({"ok": False, "text": f"{res['missing']} parágrafo(s) sem áudio ficaram em silêncio"})
            return res
        return self._bg(run)

    def delete_job(self, jid):
        self.stop_job(jid, "cancelado")  # a video still in the queue stops first
        db.delete_job(jid)
        return True

    # ---------------- leads ----------------
    def list_leads(self, status=None):
        return db.list_leads(status)

    def find_leads(self):
        return self._bg(lambda progress: leads.find_daily(progress))

    def test_youtube_key(self):
        """Lead settings' "Testar chave": one cheap call (1 unit of the 10,000 free daily). Raises the friendly reason."""
        leads._yt("channels", part="id", forHandle="@YouTube")
        return True

    def check_hidden_email(self, lid):
        """For a lead without e-mail in the description: does YouTube hide one behind "Não sou um robô"? Kept on the lead."""
        lead = next((r for r in db.list_leads() if r["id"] == lid), None)
        if not lead or lead.get("email") or lead.get("email_hidden") is not None:
            return bool(lead and lead.get("email_hidden"))
        hidden = leads.has_hidden_email(lead.get("url") or f"https://www.youtube.com/channel/{lead['channel_id']}")
        db.set_email_hidden(lid, hidden)
        return hidden

    def update_lead(self, lid, fields):
        allowed = {"status", "email", "email_draft_subject", "email_draft_body", "notes"}
        db.update_lead(lid, **{k: v for k, v in fields.items() if k in allowed})
        return True

    def send_lead_email(self, lid, to, subject, body, attachments):
        mailer.send(to, subject, body, attachments)
        db.update_lead(lid, status="enviado", contacted_on=date.today().isoformat(), email=to,
                       email_draft_subject=subject, email_draft_body=body)
        return True
