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
