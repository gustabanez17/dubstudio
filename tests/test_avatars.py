"""Channel photo next to the name on the Youtubers and Leads screens."""
from app import avatars, db
from app.api import Api


def test_small_asks_youtube_for_a_small_photo():
    big = "https://yt3.googleusercontent.com/abc=s900-c-k-c0x00ffffff-no-rj"
    assert avatars.small(big) == "https://yt3.googleusercontent.com/abc=s88-c-k-c0x00ffffff-no-rj"
    assert avatars.small("//yt3.ggpht.com/x=s176-c-k") == "https://yt3.ggpht.com/x=s88-c-k-c0x00ffffff-no-rj"
    assert avatars.small("") == ""


def test_channel_links_are_understood():
    assert avatars.channel_url("@nanndo") == "https://www.youtube.com/@nanndo"
    assert avatars.channel_url("youtube.com/@nanndo") == "https://youtube.com/@nanndo"
    assert avatars.channel_url("UC" + "a" * 22) == "https://www.youtube.com/channel/UC" + "a" * 22
    assert avatars.channel_url("https://exemplo.com") == ""
    assert avatars.is_video("https://www.youtube.com/watch?v=jNQXAC9IVRw") and avatars.is_video("youtu.be/jNQXAC9IVRw")
    assert not avatars.is_video("https://www.youtube.com/@nanndo")


def test_photo_from_the_channel_page(monkeypatch):
    class Page:
        text = '<meta property="og:image" content="https://yt3.googleusercontent.com/p=s900-c-k-c0x00ffffff-no-rj">'

        def raise_for_status(self):
            pass
    monkeypatch.setattr(avatars.requests, "get", lambda url, **k: Page())
    assert avatars.find("@nanndo").endswith("/p=s88-c-k-c0x00ffffff-no-rj")


def test_creator_photo_comes_from_the_link_or_from_their_latest_video(profile, monkeypatch):
    asked = []
    monkeypatch.setattr(avatars, "find", lambda link: asked.append(link) or "https://yt3/x=s88")
    api = Api()
    with_link = db.save_creator({"name": "Ana", "channel_url": "@ana"})
    no_link = db.save_creator({"name": "Bia"})
    api.create_job(no_link, "", "https://www.youtube.com/watch?v=jNQXAC9IVRw", "", ["en"])
    assert api.channel_avatar("creator", with_link) == "https://yt3/x=s88"
    assert api.channel_avatar("creator", no_link) == "https://yt3/x=s88"
    assert asked == ["@ana", "https://www.youtube.com/watch?v=jNQXAC9IVRw"]
    assert db.get_creator(with_link)["avatar"] == "https://yt3/x=s88"
    assert api.channel_avatar("creator", with_link) == ""  # looked up once per run
    assert len(asked) == 2


def test_a_new_channel_link_looks_the_photo_up_again(profile):
    cid = db.save_creator({"name": "Ana", "channel_url": "@ana"})
    db.set_avatar("creators", cid, "https://yt3/a")
    db.save_creator({"id": cid, "name": "Ana Souza", "channel_url": "@ana"})
    assert db.get_creator(cid)["avatar"] == "https://yt3/a"
    db.save_creator({"id": cid, "name": "Ana Souza", "channel_url": "@outra"})
    assert db.get_creator(cid)["avatar"] == ""


def test_leads_keep_the_photo_the_search_already_brought(profile):
    db.add_lead({"channel_id": "UC1", "title": "Canal", "url": "https://www.youtube.com/@c", "avatar": "https://yt3/c"})
    assert db.list_leads()[0]["avatar"] == "https://yt3/c"
