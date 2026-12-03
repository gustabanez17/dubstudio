"""Login with Google, Discord or e-mail through Supabase Auth (PKCE, no secrets in the app).

The browser opens the provider's own page; after she signs in, Supabase redirects to a tiny server on
http://localhost:<CALLBACK_PORT>/callback inside the app, which trades the code for a session.
E-mail login sends a link (and a code) to the address; either one finishes the login.

Each Supabase user id becomes a separate data profile (config.set_profile). The refresh token stays in
the Windows Credential Manager so she doesn't have to log in every time.
"""
import base64
import hashlib
import json
import os
import shutil
import socket
import time
import webbrowser
from urllib.parse import parse_qs, urlencode, urlparse

import keyring
import requests

from . import auth_config as cfg
from . import config, db

SESSION_FILE = config.ROOT_DIR / "sessao.json"   # who is logged in (no secrets: id, name, e-mail, photo)
KEYRING_USER = "login_refresh_token"
PROVIDERS = {"google": "Google", "discord": "Discord", "email": "E-mail"}

_user = None
_pending = {}  # e-mail login waiting for link/code: {"verifier", "email"}


def configured():
    return bool(cfg.SUPABASE_URL and cfg.SUPABASE_ANON_KEY)


def _headers():
    return {"apikey": cfg.SUPABASE_ANON_KEY, "Content-Type": "application/json"}


def _url(path):
    return cfg.SUPABASE_URL.rstrip("/") + "/auth/v1" + path


def _redirect():
    return f"http://localhost:{cfg.CALLBACK_PORT}/callback"


def _pkce():
    verifier = base64.urlsafe_b64encode(os.urandom(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


# ------------------------------------------------------------------ session
def _user_from(session):
    u = session["user"]
    meta = u.get("user_metadata") or {}
    provider = (u.get("app_metadata") or {}).get("provider", "email")
    return {"id": u["id"], "email": u.get("email") or meta.get("email") or "",
            "name": meta.get("full_name") or meta.get("name") or meta.get("custom_claims", {}).get("global_name")
            or (u.get("email") or "").split("@")[0],
            "avatar": meta.get("avatar_url") or meta.get("picture") or "", "provider": PROVIDERS.get(provider, provider)}


def _activate(session):
    global _user
    _user = _user_from(session)
    keyring.set_password(config.APP_NAME, KEYRING_USER, session["refresh_token"])
    SESSION_FILE.write_text(json.dumps(_user, ensure_ascii=False), encoding="utf-8")
    _open_profile(_user["id"])
    return _user


def _open_profile(uid):
    db.close()
    first = not config.PROFILES_DIR.exists() or not any(config.PROFILES_DIR.iterdir())
    target = config.PROFILES_DIR / uid
    if first and not target.exists() and (config.ROOT_DIR / "dubstudio.db").exists():
        _adopt_legacy(target)
    config.set_profile(uid)


def _adopt_legacy(target):
    """The first account to log in keeps the data created before login existed."""
    target.mkdir(parents=True, exist_ok=True)
    for name in ("dubstudio.db", "settings.json", "projetos"):
        src = config.ROOT_DIR / name
        if src.exists():
            shutil.move(str(src), str(target / name))
    for key in config.SECRET_KEYS:
        val = keyring.get_password(config.APP_NAME, key)
        if val:
            keyring.set_password(f"{config.APP_NAME}:{target.name}", key, val)
            try:
                keyring.delete_password(config.APP_NAME, key)
            except keyring.errors.PasswordDeleteError:
                pass


def init():
    """At startup: restore the last session if possible. Returns the status for the UI."""
    global _user
    if not configured():
        config.set_profile(None)
        return status()
    config.LOCKED = True
    token = keyring.get_password(config.APP_NAME, KEYRING_USER)
    if token:
        try:
            r = requests.post(_url("/token?grant_type=refresh_token"), headers=_headers(),
                              json={"refresh_token": token}, timeout=15)
            if r.ok:
                _activate(r.json())
            elif r.status_code in (400, 401):
                logout()
        except requests.RequestException:
            # offline: keep working with the last account that logged in on this PC
            if SESSION_FILE.exists():
                _user = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
                _open_profile(_user["id"])
    return status()


def status():
    return {"configured": configured(), "user": _user}


def logout():
    global _user
    token = keyring.get_password(config.APP_NAME, KEYRING_USER)
    try:
        keyring.delete_password(config.APP_NAME, KEYRING_USER)
    except keyring.errors.PasswordDeleteError:
        pass
    if token:
        try:  # best effort: end the session on Supabase too
            r = requests.post(_url("/token?grant_type=refresh_token"), headers=_headers(), json={"refresh_token": token}, timeout=8)
            if r.ok:
                requests.post(_url("/logout"), headers={**_headers(), "Authorization": "Bearer " + r.json()["access_token"]}, timeout=8)
        except requests.RequestException:
            pass
    SESSION_FILE.unlink(missing_ok=True)
    _user = None
    db.close()
    config.set_profile(None)
    config.LOCKED = configured()
    return status()


# ------------------------------------------------------------------ callback server
PAGE = """<!doctype html><meta charset="utf-8"><title>Dubstudio</title>
<body style="background:#0b0a10;color:#eeeaf7;font:16px Segoe UI,sans-serif;display:grid;place-items:center;height:90vh">
<div style="text-align:center"><h2 style="color:#9d7bff">{title}</h2><p>{msg}</p></div></body>"""


def _wait_for_code(timeout=300):
    """Serve http://localhost:PORT/callback once and return the ?code= it receives."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("127.0.0.1", cfg.CALLBACK_PORT))
    except OSError:
        raise RuntimeError("Já existe um login em andamento. Termine-o ou reabra o app.") from None
    srv.listen(5)
    srv.settimeout(1.0)
    end = time.time() + timeout
    try:
        while time.time() < end and not _cancel["flag"]:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(5)
                try:
                    req = conn.recv(8192).decode("latin-1")
                except socket.timeout:
                    continue
                path = req.split(" ")[1] if " " in req else "/"
                q = parse_qs(urlparse(path).query)
                if not urlparse(path).path.startswith("/callback"):
                    conn.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                    continue
                ok = "code" in q
                body = PAGE.format(title="Login concluído" if ok else "Não deu certo",
                                   msg="Pode fechar esta aba e voltar para o Dubstudio." if ok else
                                   (q.get("error_description", ["Tente de novo pelo app."])[0])).encode("utf-8")
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n"
                             + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
                if ok:
                    return q["code"][0]
                raise RuntimeError(q.get("error_description", ["Login cancelado."])[0])
    finally:
        srv.close()
    if _cancel["flag"]:
        return None
    raise RuntimeError("O login não foi concluído a tempo.")


_cancel = {"flag": False}


def cancel():
    _cancel["flag"] = True
    return True


def _exchange(code, verifier):
    r = requests.post(_url("/token?grant_type=pkce"), headers=_headers(),
                      json={"auth_code": code, "code_verifier": verifier}, timeout=20)
    if not r.ok:
        raise RuntimeError("Não foi possível confirmar o login: " + (r.json().get("msg") or r.json().get("error_description") or r.text)[:200])
    return _activate(r.json())


def login_oauth(provider, progress=lambda m: None):
    if provider not in ("google", "discord"):
        raise ValueError(provider)
    if not configured():
        raise RuntimeError("O login ainda não foi configurado (veja o README).")
    _cancel["flag"] = False
    verifier, challenge = _pkce()
    params = {"provider": provider, "redirect_to": _redirect(), "code_challenge": challenge, "code_challenge_method": "s256"}
    if provider == "discord":
        params["scopes"] = "identify email"
    webbrowser.open(_url("/authorize?") + urlencode(params))
    progress(f"Entre com sua conta {PROVIDERS[provider]} no navegador…")
    code = _wait_for_code()
    if code is None:
        raise RuntimeError("Login cancelado.")
    return _exchange(code, verifier)


def email_start(email, progress=lambda m: None):
    """Send the e-mail and wait for the link to be opened on this PC (the code path finishes it otherwise)."""
    if not configured():
        raise RuntimeError("O login ainda não foi configurado (veja o README).")
    email = email.strip().lower()
    if "@" not in email:
        raise RuntimeError("E-mail inválido.")
    _cancel["flag"] = False
    verifier, challenge = _pkce()
    r = requests.post(_url("/otp?") + urlencode({"redirect_to": _redirect()}), headers=_headers(), timeout=20,
                      json={"email": email, "create_user": True, "code_challenge": challenge, "code_challenge_method": "s256"})
    if r.status_code == 429:
        raise RuntimeError("Muitos e-mails em pouco tempo. Espere um minuto e tente de novo.")
    if not r.ok:
        raise RuntimeError("Não foi possível enviar o e-mail: " + r.text[:200])
    _pending.update(verifier=verifier, email=email)
    progress(f"Enviamos um e-mail para {email}. Abra o link neste PC ou digite o código no app.")
    code = _wait_for_code(timeout=900)
    if code is None:  # finished with the code from the e-mail, or cancelled
        return _user
    return _exchange(code, verifier)


def email_code(email, token):
    """Finish e-mail login with the 6-digit code from the message."""
    r = requests.post(_url("/verify"), headers=_headers(), timeout=20,
                      json={"type": "email", "email": email.strip().lower(), "token": token.strip()})
    if not r.ok:
        raise RuntimeError("Código inválido ou expirado.")
    cancel()  # stop waiting for the link
    return _activate(r.json())
