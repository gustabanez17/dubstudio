"""Paths, settings and secrets.

Secrets (API keys, Gmail app password) live in Windows Credential Manager via
`keyring`, never in plain files. Non-secret settings live in settings.json.
"""
import json
import os
from pathlib import Path

import keyring

APP_NAME = "DubStudio"
DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
DATA_DIR.mkdir(parents=True, exist_ok=True)
PROJECTS_DIR = DATA_DIR / "projetos"
PROJECTS_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "dubstudio.db"
SETTINGS_PATH = DATA_DIR / "settings.json"

SECRET_KEYS = ["youtube_api_key", "gmail_app_password", "gemini_api_key"]

DEFAULT_SETTINGS = {
    "whisper_model": "large-v3",
    "whisper_device": "auto",          # auto | cuda | cpu
    "translate_engine": "auto",        # auto | gemini | ollama | google
    "gemini_model": "gemini-2.5-flash",
    "ollama_url": "http://localhost:11434",
    "ollama_model": "qwen2.5:7b",
    "auto_translate": True,            # re-adapt a paragraph shortly after the Portuguese changes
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
    return keyring.get_password(APP_NAME, name) or ""


def set_secret(name: str, value: str) -> None:
    if name not in SECRET_KEYS:
        raise ValueError(name)
    if value:
        keyring.set_password(APP_NAME, name, value)
    else:
        try:
            keyring.delete_password(APP_NAME, name)
        except keyring.errors.PasswordDeleteError:
            pass


def secrets_status() -> dict:
    return {k: bool(get_secret(k)) for k in SECRET_KEYS}
