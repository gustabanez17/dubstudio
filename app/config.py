"""Paths, settings and secrets.

Secrets (API keys, Gmail app password) live in Windows Credential Manager via
`keyring`, never in plain files. Non-secret settings live in settings.json.
"""
import json
import os
from pathlib import Path

import keyring

APP_NAME = "DubStudio"
ROOT_DIR = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
ROOT_DIR.mkdir(parents=True, exist_ok=True)
PROFILES_DIR = ROOT_DIR / "perfis"

# Active profile. Every logged-in account has its own folder (database, settings, projects) and its own
# keys in the Credential Manager, so people sharing the app never see each other's data.
# Before login (or when login isn't configured) the paths point at ROOT_DIR.
PROFILE = None
LOCKED = False  # True while login is required and nobody is logged in
DATA_DIR = ROOT_DIR
PROJECTS_DIR = DATA_DIR / "projetos"
DB_PATH = DATA_DIR / "dubstudio.db"
SETTINGS_PATH = DATA_DIR / "settings.json"


def set_profile(profile_id):
    """Switch every path (and the secrets namespace) to the given account. None = shared/legacy folder."""
    global PROFILE, LOCKED, DATA_DIR, PROJECTS_DIR, DB_PATH, SETTINGS_PATH
    PROFILE = profile_id
    LOCKED = False
    DATA_DIR = PROFILES_DIR / profile_id if profile_id else ROOT_DIR
    PROJECTS_DIR = DATA_DIR / "projetos"
    DB_PATH = DATA_DIR / "dubstudio.db"
    SETTINGS_PATH = DATA_DIR / "settings.json"
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)


def _service():
    return f"{APP_NAME}:{PROFILE}" if PROFILE else APP_NAME


# Gemini models Google shut down (gemini-2.5-flash: Dec 1, 2026); a saved one is read as the default instead
RETIRED_GEMINI = {"gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-2.0-flash-lite",
                  "gemini-1.5-flash", "gemini-1.5-pro"}

SECRET_KEYS = ["youtube_api_key", "gmail_app_password", "gemini_api_key", "anthropic_api_key", "openai_api_key"]

DEFAULT_SETTINGS = {
    "whisper_model": "large-v3",
    "whisper_device": "auto",          # auto | cuda | cpu
    "translate_engine": "auto",        # auto (ChatGPT, else Gemini, else Claude: the first with a key) | openai | gemini | claude | ollama
    "review_engine": "auto",           # auto (another engine with a key, else none) | openai | gemini | claude | ollama | off
    "translate_parallel": 4,           # blocks of lines sent to the AI at the same time
    "openai_model": "gpt-6.2-sol",
    "openai_effort": "low",            # reasoning effort: low is enough to adapt lines and keeps it fast
    "gemini_model": "gemini-3.8-flash",  # empty or retired: translator.gemini_model() picks; a 404 switches it
    "claude_model": "claude-opus-5-5",
    "claude_effort": "high",           # low | medium | high | xhigh | max
    "ollama_url": "http://localhost:11434",
    "ollama_model": "qwen2.5:7b",
    "auto_translate": True,            # re-adapt a paragraph shortly after the Portuguese changes
    "dub_max_speed": 0.15,             # Edição: how much faster a voice may be played to fit its paragraph (0.15 = 15%)
    "dub_captions": "",                # Edição: captions burned into the video: "" (none), "limpa", "destaque" or "pop"
    "dub_music": "",                   # Edição: music bed under the voices (path of an audio file; "" = none)
    "dub_music_db": -14,               # Edição: music volume in dB (it also goes 12 dB down while someone talks)
    "dub_tighten": 0,                  # Edição: pauses after the voice longer than this (s) are cut out (0 = keep)
    "dub_format": "original",          # Edição: "original" or "vertical" (9:16 for Shorts/TikTok/Reels)
    "theme": "dark",                   # dark | light | system (follows Windows)
    "highlight_color": "#facc15",      # marker on the paragraphs already voiced (Texto total / Parágrafos)
    "gmail_address": "",
    "sender_name": "",
    "portfolio_files": [],
    "leads_per_day": 10,
    "leads_min_subscribers": 50000,
    "leads_query_terms": ["gameplay", "minecraft", "roblox", "free fire", "fortnite", "gta", "vlog", "desafio"],
    "leads_exclude_words": ["react", "reagindo", "reação", "reagi", "cortes", "corte do", "compilação",
                            "melhores momentos", "canal dark", "curiosidades", "narração", "podcast cortes"],
    "email_template_subject": "Dublagem do seu canal para outros idiomas",
    "email_template_body": (
        "Olá, {canal}!\n\n"
        "Meu nome é {remetente} e trabalho com dublagem de vídeos de YouTubers brasileiros "
        "para outros idiomas, usando a própria voz do criador. Já trabalho com canais de games e entretenimento.\n\n"
        "Vi o seu vídeo \"{video}\" e imaginei ele chegando ao público dos EUA, da América Latina e da Europa.\n\n"
        "Com as faixas de áudio em vários idiomas do YouTube, o mesmo vídeo passa a alcançar "
        "público dos EUA, América Latina e Europa sem precisar abrir outro canal.\n\n"
        "Segue meu portfólio em anexo. Posso fazer um vídeo de teste para você ver o resultado?\n\n"
        "Abraço,\n{remetente}"
    ),
}


def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        try:
            data.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
    if data.get("gemini_model") in RETIRED_GEMINI:  # saved by an older version: Google answers 404 for it now
        data["gemini_model"] = DEFAULT_SETTINGS["gemini_model"]
    return data


def save_settings(new: dict) -> dict:
    data = load_settings()
    for k, v in new.items():
        if k in SECRET_KEYS:
            continue
        data[k] = v
    SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def get_secret(name: str) -> str:
    return keyring.get_password(_service(), name) or ""


def set_secret(name: str, value: str) -> None:
    if name not in SECRET_KEYS:
        raise ValueError(name)
    if value:
        keyring.set_password(_service(), name, value)
    else:
        try:
            keyring.delete_password(_service(), name)
        except keyring.errors.PasswordDeleteError:
            pass


def secrets_status() -> dict:
    return {k: bool(get_secret(k)) for k in SECRET_KEYS}
