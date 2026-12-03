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

from . import db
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
        raise LeadsError(f"YouTube API ({r.status_code}): {r.json().get('error', {}).get('message', r.text[:200])}")
    return r.json()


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
                db.reject_channel(cid, f"poucos inscritos ({subs})")
                continue
            if country and country != "BR":
                db.reject_channel(cid, f"país {country}")
                continue
            examined += 1
            progress(f"Analisando {title} ({subs:,} inscritos)…".replace(",", "."))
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
            body = (s["email_template_body"].replace("{canal}", title).replace("{remetente}", s["sender_name"] or "")
                    .replace("{video}", uploads[0][1] if uploads else ""))
            db.add_lead({
                "channel_id": cid, "title": title, "handle": handle,
                "url": f"https://www.youtube.com/{handle}" if handle else f"https://www.youtube.com/channel/{cid}",
                "subscribers": subs, "country": country or "BR", "category": verdict["category"], "email": email,
                "reason": verdict["reason"], "score": verdict["score"],
                "email_draft_subject": s["email_template_subject"], "email_draft_body": body,
            })
            added += 1
    return {"added": added, "message": f"{added} novos leads ({examined} canais analisados)."}
