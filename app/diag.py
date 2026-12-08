"""Error log behind the "Diagnóstico" button.

Every error the app shows (errors.friendly) and every crash in a background thread is written to
%APPDATA%\\DubStudio\\logs\\erros.log with the time, where it happened and the end of the traceback. The button asks
report() for a text with the version, the settings that matter (never a key: only whether each one is saved),
the queue and the last errors, plus the errors the page itself caught, and copies it to paste in a chat.
Keys, tokens, e-mails and the Windows user name are masked before anything is written.
"""
import collections
import datetime
import os
import platform
import re
import sys
import threading
import traceback
from pathlib import Path

from . import config

MAX_BYTES = 512 * 1024  # then erros.log becomes erros.old.log and a new one starts
REPORT_LINES = 120      # lines of the log that go into the report
_lock = threading.Lock()
_recent = collections.deque(maxlen=200)  # same entries, kept in memory in case the file can't be written

_SECRETS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "AIza***"),                     # Google keys
    (re.compile(r"sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{12,}"), "sk-***"),         # OpenAI / Anthropic keys
    (re.compile(r"ya29\.[0-9A-Za-z_\-.]+"), "ya29.***"),                      # Google access tokens
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9_\-.=]{12,}"), r"\1***"),
    (re.compile(r"(?i)((?:key|token|password|senha|secret)[\"']?\s*[=:]\s*[\"']?)[^\s\"'&,}]{6,}"), r"\1***"),
    (re.compile(r"(?i)\b([a-z0-9._%+\-])[a-z0-9._%+\-]*@([a-z0-9.\-]+\.[a-z]{2,})\b"), r"\1***@\2"),
]


def log_file() -> Path:
    return config.ROOT_DIR / "logs" / "erros.log"


def scrub(text: str) -> str:
    text = str(text)
    for rx, rep in _SECRETS:
        text = rx.sub(rep, text)
    home = str(Path.home())
    if len(home) > 3:
        text = text.replace(home, "~").replace(home.replace("\\", "/"), "~").replace(home.replace("\\", "\\\\"), "~")
    return text


def _write(entry: str):
    entry = scrub(entry)
    with _lock:
        _recent.append(entry)
        try:
            f = log_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            if f.exists() and f.stat().st_size > MAX_BYTES:
                f.replace(f.with_name("erros.old.log"))
            with f.open("a", encoding="utf-8") as fh:
                fh.write(entry.rstrip() + "\n")
        except OSError:
            pass  # the log must never break what is being logged


def _now():
    return datetime.datetime.now().strftime("%d/%m %H:%M:%S")


def record(e: BaseException, shown: str = "", where: str = ""):
    """An error the person saw (or that stopped something): message, type and the last frames of the traceback."""
    if getattr(e, "_dub_logged", False):
        return
    try:
        e._dub_logged = True
    except AttributeError:
        pass
    tb = "".join(traceback.format_exception(type(e), e, e.__traceback__)[-6:]) if e.__traceback__ else ""
    head = f"{_now()} ERRO{f' [{where}]' if where else ''} {type(e).__name__}: {e}"
    if shown and shown != str(e):
        head += f"\n    mostrado: {shown}"
    _write(head + ("\n" + "\n".join("    " + l for l in tb.rstrip().splitlines()) if tb else ""))


def note(text: str):
    """Something worth knowing when reading the errors (e.g. a model switched by itself)."""
    _write(f"{_now()} AVISO {text}")


def install():
    """Crashes in background threads go to the log too (they used to print only to a console nobody sees)."""
    prev = threading.excepthook

    def hook(args):
        if args.exc_value is not None and not isinstance(args.exc_value, SystemExit):
            record(args.exc_value, where=f"thread {args.thread.name if args.thread else '?'}")
        prev(args)
    threading.excepthook = hook


def tail(n=REPORT_LINES):
    try:
        lines = log_file().read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-n:]
    except OSError:
        return "\n".join(_recent).splitlines()[-n:]


def report(page_log=None, extra=None) -> str:
    """Text for the Diagnóstico button: what was running, how it is set up and what failed."""
    from . import translator  # here: translator imports diag
    from .version import VERSION
    s = config.load_settings()
    keys = config.secrets_status()
    code = "atualização" if "updates" in str(Path(__file__).resolve()).replace("\\", "/") else "instalador"
    out = [f"Dubstudio — diagnóstico ({datetime.datetime.now().strftime('%d/%m/%Y %H:%M')})",
           f"Versão {VERSION} (código do {code}) · Windows {platform.release()} {platform.version()} · Python "
           f"{sys.version.split()[0]}{' · .exe' if getattr(sys, 'frozen', False) else ''}",
           "",
           "Tradução",
           f"  motor em uso: {translator.engine_label()} (escolha: {s.get('translate_engine')}, revisão: "
           f"{s.get('review_engine')}, blocos ao mesmo tempo: {s.get('translate_parallel')})",
           f"  modelos: ChatGPT {s.get('openai_model')} · Gemini {translator.gemini_model()} · Claude "
           f"{s.get('claude_model')} · Ollama {s.get('ollama_model')}",
           "  chaves salvas: " + ", ".join(f"{k.replace('_api_key', '').replace('_', ' ')} {'sim' if v else 'não'}"
                                           for k, v in keys.items()),
           f"Transcrição: {s.get('whisper_model')} ({s.get('whisper_device')})"]
    for k, v in (extra or {}).items():
        out.append(f"{k}: {v}")
    lines = tail()
    out += ["", f"Erros do app (últimas {len(lines)} linhas de {log_file().name}):"]
    out += [f"  {l}" for l in lines] or ["  (nenhum)"]
    page = [scrub(x) for x in (page_log or [])][-60:]
    out += ["", f"Erros da tela ({len(page)}):"]
    out += [f"  {l}" for l in page] or ["  (nenhum)"]
    return scrub("\n".join(out))
