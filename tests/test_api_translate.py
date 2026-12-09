"""Api._translate end to end with a fake engine: guide cache, context, notes per paragraph."""
import pytest

from app import db, translator
from app.api import Api

from test_translator import Fake, payload


@pytest.fixture
def setup(engines_one, profile):
    cid = db.save_creator({"name": "Ana", "cps": {"en": 15}})
    jid = db.create_job(cid, "Vídeo", "")
    segs = [{"id": i, "text": f"frase {i}", "start": i * 3.0, "end": i * 3.0 + 2.0} for i in (1, 2, 3)]
    db.update_job(jid, segments=segs, translations={"en": {}}, tr_src={}, parts_done={}, tr_notes={}, bible={})
    api = Api()
    events = []
    api._emit = lambda *a: events.append(a)
    return api, jid, events


@pytest.fixture
def engines_one(monkeypatch):
    from app import config

    gem = Fake()
    monkeypatch.setitem(translator.CALLS, "gemini", gem)
    monkeypatch.setattr(config, "get_secret", lambda name: "k" if name == "gemini_api_key" else "")
    return gem


def test_translate_saves_texts_notes_and_caches_the_guide(setup, engines_one):
    api, jid, events = setup
    gem = engines_one
    gem.lines = lambda u, s: {"lines": [{"id": r["id"], "variants": ["x" * 80 if r["id"] == "2" else f"ok {r['id']}"]}
                                        for r in payload(u)]}
    r = api._translate(jid, "en", None, False, lambda m: None)
    assert r == {"count": 3, "issues": 1, "warning": ""}
    job = db.get_job(jid)
    assert job["translations"]["en"] == {"1": "ok 1", "2": "x" * 80, "3": "ok 3"}
    assert "passa do tempo" in job["tr_notes"]["en"]["2"]
    assert job["bible"]["en"]["data"]["summary"] == "s"
    assert ("notes", jid, "en", job["tr_notes"]["en"], ["1", "2", "3"]) in events

    # she fixes paragraph 2 by hand: its warning goes away
    api.save_translations(jid, "en", {"2": "curta"})
    assert db.get_job(jid)["tr_notes"]["en"] == {}

    # redo paragraph 1: the guide comes from the cache and the other lines are context
    gem.calls.clear()
    api._translate(jid, "en", [1], True, lambda m: None)
    assert not gem.of("bible")
    user = gem.of("lines")[0]
    assert "=> curta" in user and "=> ok 3" in user


def test_guide_is_rebuilt_when_the_script_changes(setup, engines_one):
    api, jid, _ = setup
    api._translate(jid, "en", None, False, lambda m: None)
    api.save_script(jid, ["frase 1", "frase 2 mudou", "frase 3"])
    engines_one.calls.clear()
    api._translate(jid, "en", None, False, lambda m: None)
    assert len(engines_one.of("bible")) == 1
    assert [r["id"] for r in payload(engines_one.of("lines")[0])] == ["2"]


def test_remove_language_drops_notes_and_guide(setup):
    api, jid, _ = setup
    api._translate(jid, "en", None, False, lambda m: None)
    api.remove_language(jid, "en")
    job = db.get_job(jid)
    assert "en" not in job["tr_notes"] and "en" not in job["bible"]
