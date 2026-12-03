"""Channel photo (avatar) of a YouTuber or lead, from the channel link.

First the channel page itself (free, no key, no quota): its og:image is the avatar. If that fails and a YouTube
API key is configured, channels.list (1 unit). The URL is stored, asked for at a small size: the app shows it at
~44 px, so quality does not matter.
"""
import html
import re

import requests

SIZE = 88  # px requested from YouTube (2× the size shown)
_META = re.compile(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', re.I)
_JSON = re.compile(r'"avatar":\{"thumbnails":\[\{"url":"([^"]+)"')
_ID = re.compile(r"/channel/(UC[\w-]{22})")


def small(url: str) -> str:
    """yt3 avatar URLs carry the size as =s900-…; ask for a small one."""
    if not url:
        return ""
    url = html.unescape(url)
    if url.startswith("//"):
        url = "https:" + url
    return re.sub(r"=s\d+(-[^/?]*)?$", f"=s{SIZE}-c-k-c0x00ffffff-no-rj", url) if "=s" in url else url


def channel_url(link: str) -> str:
    """Accepts https://www.youtube.com/@x, youtube.com/@x, @x, a channel id or a /channel/ link."""
    link = (link or "").strip()
    if not link:
        return ""
    if re.fullmatch(r"UC[\w-]{22}", link):
        return f"https://www.youtube.com/channel/{link}"
    if link.startswith("@"):
        return f"https://www.youtube.com/{link}"
    if not link.startswith("http"):
        link = "https://" + link
    return link if "youtube.com" in link or "youtu.be" in link else ""


_VIDEO = re.compile(r"(youtu\.be/|[?&]v=|/shorts/|/live/)[\w-]{11}")
_OWNER = re.compile(r'"(?:channelId|externalChannelId)":"(UC[\w-]{22})"')


def is_video(link: str) -> bool:
    return bool(_VIDEO.search(link or ""))


def channel_of_video(link: str) -> str:
    """Channel link of a YouTube video link ('' if not found)."""
    url = link if link.startswith("http") else "https://" + link
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"}, cookies={"CONSENT": "YES+1"})
    r.raise_for_status()
    m = _OWNER.search(r.text)
    return f"https://www.youtube.com/channel/{m.group(1)}" if m else ""


def from_page(link: str) -> str:
    url = channel_url(link)
    if not url:
        return ""
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "pt-BR,pt;q=0.9"},
                     cookies={"CONSENT": "YES+1"})
    r.raise_for_status()
    m = _META.search(r.text) or _JSON.search(r.text)  # og:image is the channel's own photo
    return small(m.group(1)) if m else ""


def from_api(link: str) -> str:
    from . import leads
    from .config import get_secret

    if not get_secret("youtube_api_key"):
        return ""
    url = channel_url(link)
    m = _ID.search(url)
    handle = re.search(r"/(@[\w.-]+)", url)
    if m:
        params = {"id": m.group(1)}
    elif handle:
        params = {"forHandle": handle.group(1)}
    else:
        return ""
    items = leads._yt("channels", part="snippet", **params).get("items", [])
    thumbs = items[0]["snippet"].get("thumbnails", {}) if items else {}
    return small((thumbs.get("default") or thumbs.get("medium") or {}).get("url", ""))


def find(link: str) -> str:
    """Avatar URL for a channel (or video) link, or '' when it cannot be found (no link, offline, not YouTube)."""
    if is_video(link):
        try:
            link = channel_of_video(link)
        except Exception:  # noqa: BLE001
            return ""
    for how in (from_page, from_api):
        try:
            url = how(link)
        except Exception:  # noqa: BLE001 - offline, blocked, quota…: the screen just shows the initial instead
            url = ""
        if url:
            return url
    return ""
