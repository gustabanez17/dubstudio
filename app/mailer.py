"""Send e-mail from her Gmail via SMTP with an App Password (Google account > Security > App passwords)."""
import mimetypes
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from .config import get_secret, load_settings


def send(to: str, subject: str, body: str, attachments: list[str]):
    s = load_settings()
    user, pwd = s["gmail_address"], get_secret("gmail_app_password")
    if not user or not pwd:
        raise RuntimeError("Configure o Gmail e a senha de app em Configurações.")
    msg = EmailMessage()
    msg["From"] = f"{s['sender_name']} <{user}>" if s["sender_name"] else user
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    for p in attachments:
        path = Path(p)
        if not path.exists():
            raise RuntimeError(f"Anexo não encontrado: {p}")
        ctype, _ = mimetypes.guess_type(path.name)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as smtp:
        smtp.login(user, pwd.replace(" ", ""))
        smtp.send_message(msg)
