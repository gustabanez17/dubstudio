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
import traceback
import uuid
import webbrowser
from datetime import date
from pathlib import Path

import webview

from . import align, auth, config, db, leads, mailer, media, premiere, script_tools, transcribe, translator, updater
from .languages import default_cps, names
from .version import VERSION


def _safe(name):
    return re.sub(r"[^\w\- ]", "_", name)[:60].strip() or "video"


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


class Api:
    def __init__(self):
        self._window = None
        self._lock = threading.RLock()  # serialises read-modify-write of a job (UI edits vs. translation thread)

    # ---------------- infra ----------------
    def _js(self, code):
        if self._window:
            self._window.evaluate_js(code)

    def _push(self, task, kind, payload):
        self._js(f"window.onTask({json.dumps(task)}, {json.dumps(kind)}, {json.dumps(payload, ensure_ascii=False, default=str)})")

    def _emit(self, name, *args):
        self._js(f"window.onEvent && window.onEvent({json.dumps(name)}, ...{json.dumps(list(args), ensure_ascii=False)})")

    def _bg(self, fn, *args):
        task = uuid.uuid4().hex[:8]

        def runner():
            try:
                result = fn(*args, progress=lambda m: self._push(task, "progress", m))
                self._push(task, "done", result)
            except Exception as e:  # noqa: BLE001 - surface every failure in the UI
                traceback.print_exc()
                self._push(task, "error", str(e))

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
            "docx": ("Roteiro (*.docx;*.txt)",),
            "any": ("Todos os arquivos (*.*)",),
        }[kind]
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

    # ---------------- updates ----------------
    def check_update(self):
        return updater.check()

    def install_update(self):
        return self._bg(lambda progress: updater.install(progress))

    def restart(self):
        """Reopen the app (loads the update just installed) and close this window."""
        args = [sys.executable] + (sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv)
        subprocess.Popen(args, close_fds=True)  # noqa: S603 - relaunches this same program
        threading.Timer(0.3, lambda: self._window.destroy()).start()
        return True

    # ---------------- creators ----------------
    def list_creators(self):
        return db.list_creators()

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
    def list_jobs(self):
        return db.list_jobs()

    def get_job(self, jid):
        job = db.get_job(jid)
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
        db.update_job(jid, segments=segs, translations={lang: {} for lang in languages},
                      status="na fila", parts_done={}, tr_src={})
        return jid

    def attach_source(self, jid, source):
        """Add a video (link or file) to a job that only had the script."""
        source = (source or "").strip().strip('"')
        if source.startswith("http"):
            db.update_job(jid, source_url=source, video_path="")
        else:
            db.update_job(jid, video_path=source)
        return True

    def process_job(self, jid):
        """Download (link) -> transcribe -> fit her script to the video's timing -> adapt every language."""
        def work(progress):
            job = db.get_job(jid)
            creator = db.get_creator(job["creator_id"]) or {}
            d = self._job_dir(job)
            if job["source_url"] and not job["video_path"]:
                db.update_job(jid, status="baixando vídeo")
                r = media.download_video(job["source_url"], d, progress)
                fields = {"video_path": r["path"]}
                if job["title"] == "Vídeo do YouTube":
                    fields["title"] = r["title"]
                db.update_job(jid, **fields)
                job = db.get_job(jid)
            fixes = 0
            if job["video_path"]:
                db.update_job(jid, status="transcrevendo")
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
                    db.update_job(jid, segments=segs)
            job = db.get_job(jid)
            if not job["segments"]:
                raise RuntimeError("Nada para traduzir: cole o roteiro ou informe o vídeo.")
            warn = ""
            for lang in job["translations"]:
                db.update_job(jid, status="traduzindo")
                try:
                    self._translate(jid, lang, None, False, progress)
                except Exception as e:  # noqa: BLE001 - the script is ready even if translation failed
                    warn = f"Tradução não concluída: {e}"
            db.update_job(jid, status="em revisão")
            return {"paragraphs": len(job["segments"]), "glossary_fixes": fixes, "warning": warn}
        return self._bg(work)

    def save_script(self, jid, texts):
        """Full Portuguese script as a list of paragraphs. Keeps ids/translations of surviving paragraphs."""
        with self._lock:
            job = db.get_job(jid)
            segs = align.restructure(job["segments"], [t.strip() for t in texts if t.strip()], self._words(job))
            alive = {str(s["id"]) for s in segs}
            tr = {lang: {k: v for k, v in m.items() if k in alive} for lang, m in job["translations"].items()}
            src = {lang: {k: v for k, v in m.items() if k in alive} for lang, m in job["tr_src"].items()}
            done = {k: v for k, v in job["parts_done"].items() if k.split(":")[-1] in alive}
            db.update_job(jid, segments=segs, translations=tr, tr_src=src, parts_done=done)
        return {"segments": segs, "slots": script_tools.slots(segs), "translations": tr, "tr_src": src, "parts_done": done}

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
            for k in texts:
                if str(k) in pt:
                    src[str(k)] = pt[str(k)]
            db.update_job(jid, translations=job["translations"], tr_src=job["tr_src"])
        return True

    def remove_language(self, jid, lang):
        with self._lock:
            job = db.get_job(jid)
            job["translations"].pop(lang, None)
            job["tr_src"].pop(lang, None)
            done = {k: v for k, v in job["parts_done"].items() if not k.startswith(lang + ":")}
            db.update_job(jid, translations=job["translations"], tr_src=job["tr_src"], parts_done=done)
        return True

    def _translate(self, jid, lang, ids, force, progress):
        job = db.get_job(jid)
        creator = db.get_creator(job["creator_id"]) or {}
        sl = script_tools.slots(job["segments"])
        cps = script_tools.cps_for(creator, lang)
        tr = job["translations"].get(lang, {})
        src = job["tr_src"].get(lang, {})
        want = set(ids) if ids is not None else None
        items, context = [], []
        for s in job["segments"]:
            k = str(s["id"])
            if want is not None:
                pick = s["id"] in want
            else:
                pick = force or (not job["parts_done"].get(f"{lang}:{k}")
                                 and not (tr.get(k, "").strip() and src.get(k) == s["text"]))
            if pick and s["text"].strip():
                slot = sl[s["id"]]
                items.append({"id": s["id"], "text": s["text"], "seconds": slot["ideal"],
                              "chars": max(4, round(slot["ideal"] * cps)), "max": max(6, round(slot["max"] * cps))})
            elif not items and tr.get(k, "").strip():
                context.append({"pt": s["text"], "tr": tr[k]})
        if not items:
            return 0
        used = {str(i["id"]): i["text"] for i in items}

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

        translator.adapt(items, lang, creator, context, progress, on_chunk)
        return len(items)

    def translate(self, jid, lang, ids=None, force=False):
        """Adapt paragraphs to `lang`. ids=None: every paragraph without an up-to-date translation
        (or all of them with force=True), skipping the ones she marked as done."""
        return self._bg(lambda progress: {"count": self._translate(jid, lang, ids, force, progress)})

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
            fits = {s["id"]: script_tools.fit(texts.get(str(s["id"]), ""), sl[s["id"]], cps) for s in job["segments"]}
            path = premiere.export(job, lang, lang_name, texts, fits, str(d / f"{base}_{lang}_premiere.xml"))
            script_tools.export_srt(job["segments"], texts, str(d / f"{base}_{lang}.srt"))
        else:
            raise ValueError(kind)
        return {"path": path, "folder": str(d)}

    def delete_job(self, jid):
        db.delete_job(jid)
        return True

    # ---------------- leads ----------------
    def list_leads(self, status=None):
        return db.list_leads(status)

    def find_leads(self):
        return self._bg(lambda progress: leads.find_daily(progress))

    def update_lead(self, lid, fields):
        allowed = {"status", "email", "email_draft_subject", "email_draft_body", "notes"}
        db.update_lead(lid, **{k: v for k, v in fields.items() if k in allowed})
        return True

    def send_lead_email(self, lid, to, subject, body, attachments):
        mailer.send(to, subject, body, attachments)
        db.update_lead(lid, status="enviado", contacted_on=date.today().isoformat(), email=to,
                       email_draft_subject=subject, email_draft_body=body)
        return True
