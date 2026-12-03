import json

import pytest

from app import db, leads


def channel(cid="UC1", title="Canal", desc="", subs=500_000, country="BR"):
    return {"id": cid, "snippet": {"title": title, "description": desc, "country": country},
            "statistics": {"subscriberCount": str(subs)}, "contentDetails": {}}


EXCLUDE = ["react", "cortes"]


def test_react_channel_is_rejected():
    v = leads.classify(channel(), ["REACT ao vídeo", "react de novo", "vlog"], EXCLUDE)
    assert v == {"fit": False, "reason": "parece canal de 'react'"}


def test_one_react_video_is_not_enough():
    assert leads.classify(channel(), ["react ao vídeo", "vlog", "desafio"], EXCLUDE)["fit"] is True


def test_channel_already_in_another_language_is_rejected():
    v = leads.classify(channel(desc="Check our English channel!"), ["vlog"], EXCLUDE)
    assert v["fit"] is False and "english channel" in v["reason"]


def test_no_recent_videos():
    assert leads.classify(channel(), [], EXCLUDE)["fit"] is False


def test_gaming_channel_with_email_scores_high():
    v = leads.classify(channel(desc="Contato: canal.biz@gmail.com", subs=3_000_000),
                       ["Minecraft hardcore", "Roblox brookhaven", "vlog"], EXCLUDE)
    assert v["fit"] and v["category"] == "gaming" and v["email"] == "canal.biz@gmail.com"
    assert v["score"] == 100


def test_general_channel_without_email():
    v = leads.classify(channel(subs=100_000), ["vlog", "desafio", "viagem"], EXCLUDE)
    assert v["category"] == "geral" and v["email"] == "" and v["score"] == 12
    assert "sem e-mail" in v["reason"]


def test_find_daily_filters_and_saves(profile, monkeypatch):
    chans = [channel("UCsmall", subs=1_000), channel("UCpt", country="PT"),
             channel("UCdub", title="Dublado"), channel("UCgood", title="Bom Canal", desc="x@y.com")]

    def fake_yt(path, **params):
        if path == "search":
            return {"items": [{"snippet": {"channelId": c["id"]}} for c in chans]}
        if path == "channels":
            return {"items": chans}
        raise AssertionError(path)

    monkeypatch.setattr(leads, "_yt", fake_yt)
    # video ids carry the channel id, so the fake audio check knows whose video it is
    monkeypatch.setattr(leads, "recent_uploads",
                        lambda ch: [(f"{ch['id']}-v1", "Minecraft ep 1"), (f"{ch['id']}-v2", "Minecraft ep 2")])
    monkeypatch.setattr(leads, "has_multi_audio",
                        lambda ids: (True, "já tem faixas: en, pt") if ids[0].startswith("UCdub") else (False, ""))
    profile.save_settings({"leads_query_terms": ["minecraft"], "sender_name": "Gustavo"})

    res = leads.find_daily(limit=5)
    assert res["added"] == 1
    [lead] = db.list_leads()
    assert lead["channel_id"] == "UCgood" and lead["email"] == "x@y.com"
    assert "Bom Canal" in lead["email_draft_body"] and "Gustavo" in lead["email_draft_body"]
    for cid in ("UCsmall", "UCpt", "UCdub"):
        assert db.known_channel(cid)
    assert leads.find_daily(limit=1)["added"] == 0  # daily limit already reached


@pytest.mark.parametrize("body,expected", [
    # what Google answered for her key: access denied, no "not enabled" reason
    ({"code": 403, "message": "Permission denied on the service.", "status": "PERMISSION_DENIED",
      "details": [{"reason": "ACCESS_DENIED", "metadata": {"service": "youtube.googleapis.com"}}]},
     "conta de serviço"),
    ({"code": 403, "message": "YouTube Data API v3 has not been used in project 123 before or it is disabled.",
      "details": [{"reason": "SERVICE_DISABLED",
                   "metadata": {"activationUrl": "https://console.developers.google.com/apis/api/youtube.googleapis.com/overview?project=123"}}]},
     "project=123"),
    ({"code": 403, "message": "Requests to this API youtube.googleapis.com method x are blocked.",
      "details": [{"reason": "API_KEY_SERVICE_BLOCKED"}]}, "Restrições de API"),
    ({"code": 400, "message": "API key not valid. Please pass a valid API key.",
      "details": [{"reason": "API_KEY_INVALID"}]}, "está errada"),
])
def test_youtube_refusals_say_how_to_fix(monkeypatch, body, expected):
    class Resp:
        status_code = body["code"]
        text = json.dumps({"error": body})

        def json(self):
            return json.loads(self.text)

    monkeypatch.setattr(leads, "get_secret", lambda name: "k")
    monkeypatch.setattr(leads.requests, "get", lambda *a, **k: Resp())
    with pytest.raises(leads.LeadsError, match=expected):
        leads._yt("search", q="x")


class Page:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def test_hidden_business_email_is_only_detected_never_read(monkeypatch):
    asked = []
    hidden = '"videoCountText":"196 vídeos","signInForBusinessEmail":{"content":"Faça login para ver este endereço de e-mail"}'
    monkeypatch.setattr(leads.requests, "get", lambda url, **k: asked.append(url) or Page(hidden))
    assert leads.has_hidden_email("https://www.youtube.com/@familialeao166/") is True
    assert asked == ["https://www.youtube.com/@familialeao166/about"]
    monkeypatch.setattr(leads.requests, "get", lambda url, **k: Page('"videoCountText":"10 vídeos"'))
    assert leads.has_hidden_email("https://www.youtube.com/@outro") is False


def test_older_leads_are_checked_once_and_the_answer_is_kept(profile, monkeypatch):
    from app.api import Api

    db.add_lead({"channel_id": "UC1", "title": "Filhote de leão", "url": "https://www.youtube.com/@familialeao166"})
    db.add_lead({"channel_id": "UC2", "title": "Com e-mail", "url": "https://www.youtube.com/@x", "email": "a@b.com"})
    calls = []
    monkeypatch.setattr(leads, "has_hidden_email", lambda url: calls.append(url) or True)
    by_title = {r["title"]: r["id"] for r in db.list_leads()}
    api = Api()
    assert api.check_hidden_email(by_title["Filhote de leão"]) is True
    assert api.check_hidden_email(by_title["Filhote de leão"]) is True  # kept: YouTube is not asked again
    assert api.check_hidden_email(by_title["Com e-mail"]) is False  # has an e-mail already: nothing to check
    assert calls == ["https://www.youtube.com/@familialeao166"]
    assert {r["title"]: r["email_hidden"] for r in db.list_leads()} == {"Filhote de leão": 1, "Com e-mail": None}


def test_lead_settings_test_button_uses_one_cheap_call(monkeypatch):
    from app.api import Api

    seen = []
    monkeypatch.setattr(leads, "_yt", lambda path, **p: seen.append((path, p)) or {"items": []})
    assert Api().test_youtube_key() is True
    assert seen == [("channels", {"part": "id", "forHandle": "@YouTube"})]


def test_subscribers_written_like_youtube():
    assert [leads.subs_short(n) for n in (999, 1500, 366000, 973999, 1250000, 1560000, 12345678, 1_000_000_000)] == \
        ["999", "1,5 mil", "366 mil", "973 mil", "1,25 mi", "1,56 mi", "12,3 mi", "1 bi"]
