"""Daily lead finder: Brazilian channels that only publish Portuguese audio.

1. YouTube Data API: recent popular videos in Brazil (regionCode=BR, relevanceLanguage=pt) for
   rotating search terms -> their channels (search.list costs 100 of the 10,000 free daily units).
2. channels.list: subscribers, country, description (1 unit per 50 channels).
3. yt-dlp: inspect the audio tracks of recent videos; any video with more than one audio language
   means the creator already dubs -> skipped.
4. Rules (free): reject react/cuts/dark channels by keywords in recent titles and description,
   pick up a public business e-mail from the description, score by size and gaming content.
"""
import random
import re
from datetime import datetime, timedelta, timezone

import requests

from . import avatars, db
from .config import get_secret, load_settings

YT = "https://www.googleapis.com/youtube/v3"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


class LeadsError(RuntimeError):
    pass


def _yt(path, **params):
    key = get_secret("youtube_api_key")
    if not key:
        raise LeadsError("Configure a chave da YouTube Data API em Configurações.")
    r = requests.get(f"{YT}/{path}", params={**params, "key": key}, timeout=30)
    if r.status_code == 403 and "quota" in r.text.lower():
        raise LeadsError("Cota diária da YouTube API esgotada; volta amanhã.")
    if r.status_code >= 400:
        raise LeadsError(youtube_error(r))
    return r.json()


def youtube_error(r) -> str:
    """Google's refusal, in words that say what to click. The `reason` in the error details tells the cases apart."""
    try:
        err = r.json().get("error", {})
    except ValueError:
        err = {}
    details = err.get("details") or []
    reasons = {d.get("reason", "") for d in details} | {e.get("reason", "") for e in err.get("errors") or []}
    low = r.text.lower()
    if "api key not valid" in low or "API_KEY_INVALID" in reasons:
        return ("A chave da YouTube API está errada. Copie de novo em console.cloud.google.com → Credenciais e cole "
                "em Configurações.")
    if "API_KEY_SERVICE_BLOCKED" in reasons or "are blocked" in low:
        return ("A chave tem restrição de API que não inclui a YouTube Data API v3. Em Credenciais → a chave → "
                "Restrições de API, marque “YouTube Data API v3” e salve.")
    if reasons & {"SERVICE_DISABLED", "accessNotConfigured"} or "has not been used" in low:
        link = next((m.get("activationUrl") for m in (d.get("metadata") or {} for d in details) if m.get("activationUrl")),
                    "console.cloud.google.com → Biblioteca → “YouTube Data API v3”")
        return (f"A YouTube Data API v3 não está ativada no projeto dessa chave. Abra {link}, clique em Ativar, espere "
                "uns 5 minutos e tente de novo.")
    if r.status_code == 403 and ("ACCESS_DENIED" in reasons or "permission denied on the service" in low):
        return ("O Google negou o acesso dessa chave à YouTube Data API. No Google Cloud, no mesmo projeto da chave, "
                "confira: 1) Biblioteca → “YouTube Data API v3” aparece como Ativada; 2) Credenciais → a chave → "
                "Restrições de API: “Não restringir” ou com “YouTube Data API v3” marcada; 3) a chave não pode estar "
                "vinculada a uma conta de serviço (o YouTube não aceita): se estiver, crie uma chave nova sem essa "
                "opção e cole em Configurações. Depois de mudar, espere uns 5 minutos.")
    return f"YouTube API ({r.status_code}): {err.get('message') or r.text[:200]}"


def audio_languages(video_id: str) -> set[str]:
    """Distinct audio-track languages YouTube serves for a video (via yt-dlp, no download)."""
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    langs = set()
    for f in info.get("formats", []):
        if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none"):
            if f.get("language"):
                langs.add(f["language"].split("-")[0].lower())
    return langs


def has_multi_audio(video_ids) -> tuple[bool, str]:
    for vid in video_ids:
        try:
            langs = audio_languages(vid)
        except Exception:  # noqa: BLE001 - private/age-gated video: try the next one
            continue
        if len(langs) > 1:
            return True, f"vídeo {vid} já tem faixas: {', '.join(sorted(langs))}"
    return False, ""


GAMING = ["minecraft", "roblox", "free fire", "fortnite", "gta", "jogo", "gameplay", "game", "brookhaven",
          "among us", "valorant", "cs2", "lol", "pokémon", "pokemon", "terraria", "fnaf"]
OTHER_LANG_HINTS = ["english channel", "canal em inglês", "canal em espanhol", "en español", "in english",
                    "english version", "versão em inglês", "dubbed"]


def classify(ch, recent_titles, exclude_words):
    """Rule-based (free) qualification. Returns fit, score 0-100, category, reason, email."""
    desc = ch["snippet"].get("description", "")
    blob = (ch["snippet"]["title"] + " " + desc + " " + " ".join(recent_titles)).lower()
    for w in exclude_words:
        hits = sum(1 for t in recent_titles if w in t.lower()) + (w in desc.lower()) * 2
        if hits >= 2:
            return {"fit": False, "reason": f"parece canal de '{w}'"}
    for w in OTHER_LANG_HINTS:
        if w in blob:
            return {"fit": False, "reason": f"descrição cita outro idioma ('{w}')"}
    if not recent_titles:
        return {"fit": False, "reason": "sem vídeos recentes"}
    subs = int(ch["statistics"].get("subscriberCount", 0))
    gaming_hits = sum(1 for t in recent_titles if any(g in t.lower() for g in GAMING))
    category = "gaming" if gaming_hits >= max(2, len(recent_titles) // 3) else "geral"
    score = min(60, int(subs / 50000))  # size: up to 60 points (3M+ subs)
    score += 25 if category == "gaming" else 10
    email = next(iter(EMAIL_RE.findall(desc)), "")
    score += 15 if email else 0
    reason = (f"{category}, {gaming_hits}/{len(recent_titles)} vídeos recentes de jogos, só áudio em português"
              + ("" if email else "; sem e-mail na descrição"))
    return {"fit": True, "score": min(score, 100), "category": category, "reason": reason, "email": email}


def subs_short(n: int) -> str:
    """Subscriber count as YouTube writes it in Portuguese: 999, 1,5 mil, 366 mil, 1,25 mi, 12,3 mi, 1 bi."""
    n = int(n or 0)
    for size, unit in ((1_000_000_000, "bi"), (1_000_000, "mi"), (1_000, "mil")):
        if n >= size:
            v = n / size
            digits = 2 if v < 10 else 1 if v < 100 else 0  # 3 significant digits, cut (YouTube never rounds up)
            v = int(v * 10 ** digits) / 10 ** digits
            return f"{v:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",") + f" {unit}"
    return str(n)


def has_hidden_email(url: str) -> bool:
    """True when the channel has a business e-mail that YouTube only shows after "Não sou um robô".

    Only looks for the button on the public About page; the e-mail itself is never read (that check is YouTube's
    protection against automated collection, so the person opens the channel and reveals it by hand)."""
    r = requests.get(url.rstrip("/") + "/about", timeout=20, cookies={"CONSENT": "YES+1"},
                     headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "pt-BR,pt;q=0.9"})
    r.raise_for_status()
    return "signInForBusinessEmail" in r.text or "businessEmailRevealButton" in r.text


def recent_uploads(channel):
    uploads = channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
    if not uploads:
        return []
    items = _yt("playlistItems", part="snippet", playlistId=uploads, maxResults=10).get("items", [])
    return [(i["snippet"]["resourceId"]["videoId"], i["snippet"]["title"]) for i in items]


def find_daily(progress=lambda m: None, limit=None):
    s = load_settings()
    limit = limit or s["leads_per_day"]
    already = db.leads_found_today()
    want = max(0, limit - already)
    if want == 0:
        return {"added": 0, "message": f"Já foram encontrados {already} leads hoje."}

    terms = list(s["leads_query_terms"])
    random.shuffle(terms)
    after = (datetime.now(timezone.utc) - timedelta(days=21)).strftime("%Y-%m-%dT%H:%M:%SZ")
    added, examined = 0, 0

    for term in terms:
        if added >= want:
            break
        progress(f"Buscando vídeos em alta: \"{term}\"…")
        res = _yt("search", part="snippet", type="video", q=term, regionCode="BR", relevanceLanguage="pt",
                  order="viewCount", publishedAfter=after, maxResults=50)
        ids = list(dict.fromkeys(i["snippet"]["channelId"] for i in res.get("items", [])))
        ids = [c for c in ids if not db.known_channel(c)]
        if not ids:
            continue
        chans = _yt("channels", part="snippet,statistics,contentDetails", id=",".join(ids[:50])).get("items", [])
        chans.sort(key=lambda c: int(c["statistics"].get("subscriberCount", 0)), reverse=True)

        for ch in chans:
            if added >= want:
                break
            cid, title = ch["id"], ch["snippet"]["title"]
            subs = int(ch["statistics"].get("subscriberCount", 0))
            country = ch["snippet"].get("country", "")
            if subs < s["leads_min_subscribers"]:
                db.reject_channel(cid, f"poucos inscritos ({subs_short(subs)})")
                continue
            if country and country != "BR":
                db.reject_channel(cid, f"país {country}")
                continue
            examined += 1
            progress(f"Analisando {title} ({subs_short(subs)} inscritos)…")
            uploads = recent_uploads(ch)
            multi, why = has_multi_audio([v for v, _ in uploads[:4]])
            if multi:
                db.reject_channel(cid, why)
                continue
            verdict = classify(ch, [t for _, t in uploads], s["leads_exclude_words"])
            if not verdict["fit"]:
                db.reject_channel(cid, verdict["reason"])
                continue
            email = verdict["email"]
            handle = ch["snippet"].get("customUrl", "")
            url = f"https://www.youtube.com/{handle}" if handle else f"https://www.youtube.com/channel/{cid}"
            hidden = None
            if not email:
                try:
                    hidden = has_hidden_email(url)
                except Exception:  # noqa: BLE001 - offline/blocked: the screen checks it again later
                    hidden = None
            body = (s["email_template_body"].replace("{canal}", title).replace("{remetente}", s["sender_name"] or "")
                    .replace("{video}", uploads[0][1] if uploads else ""))
            db.add_lead({
                "channel_id": cid, "title": title, "handle": handle,
                "url": url, "email_hidden": hidden,
                "subscribers": subs, "country": country or "BR", "category": verdict["category"], "email": email,
                "reason": verdict["reason"], "score": verdict["score"],
                "email_draft_subject": s["email_template_subject"], "email_draft_body": body,
                "avatar": avatars.small((ch["snippet"].get("thumbnails", {}).get("default") or {}).get("url", "")),
            })
            added += 1
    return {"added": added, "message": f"{added} novos leads ({examined} canais analisados)."}
