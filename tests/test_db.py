from app import db


def test_creator_round_trip(profile):
    cid = db.save_creator({"name": "Ana", "languages": ["en", "es"], "cps": {"en": 16}})
    c = db.get_creator(cid)
    assert c["languages"] == ["en", "es"] and c["cps"] == {"en": 16}
    db.set_creator_cps(cid, "es", 15.5)
    assert db.get_creator(cid)["cps"] == {"en": 16, "es": 15.5}


def test_progress_traffic_light():
    segs = [{"id": 1}, {"id": 2}]
    tr = {"en": {}, "es": {}}
    assert db.progress(segs, tr, {})[1] == "vermelho"
    assert db.progress(segs, tr, {"en:1": True}) == ({"en": 1, "es": 0}, "amarelo")
    all_done = {f"{lang}:{i}": True for lang in tr for i in (1, 2)}
    assert db.progress(segs, tr, all_done)[1] == "verde"


def test_done_at_follows_the_checkboxes(profile):
    jid = db.create_job(None, "Vídeo", "v.mp4")
    db.update_job(jid, segments=[{"id": 1, "text": "Oi"}], translations={"en": {"1": "Hi"}})
    assert db.get_job(jid)["done_at"] == ""
    db.update_job(jid, parts_done={"en:1": True})
    assert db.get_job(jid)["done_at"] != ""
    db.update_job(jid, parts_done={})
    assert db.get_job(jid)["done_at"] == ""


def test_list_jobs_summary(profile):
    cid = db.save_creator({"name": "Ana"})
    jid = db.create_job(cid, "Vídeo", "v.mp4")
    db.update_job(jid, segments=[{"id": 1, "text": "Oi"}, {"id": 2, "text": "Tchau"}],
                  translations={"en": {"1": "Hi", "2": " "}})
    [j] = db.list_jobs()
    assert j["creator"] == "Ana" and j["phrases"] == 2
    assert j["languages"] == {"en": 1} and j["light"] == "vermelho"


def test_leads_are_not_duplicated(profile):
    lead = {"channel_id": "UC1", "title": "Canal", "url": "https://youtube.com/@c"}
    db.add_lead(lead)
    db.add_lead(lead)
    assert len(db.list_leads()) == 1
    assert db.leads_found_today() == 1
    assert db.known_channel("UC1")
    db.reject_channel("UC2", "react")
    assert db.known_channel("UC2") and not db.known_channel("UC3")


def test_old_database_is_migrated(profile):
    import sqlite3

    conn = sqlite3.connect(profile.DB_PATH)
    conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, creator_id INTEGER, title TEXT, "
                 "video_path TEXT, status TEXT DEFAULT 'novo', segments TEXT DEFAULT '[]', dubs TEXT DEFAULT '{}', "
                 "created_at TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO jobs (title) VALUES ('antigo')")
    conn.commit()
    conn.close()
    [j] = db.list_jobs()
    assert j["title"] == "antigo" and j["languages"] == {}
