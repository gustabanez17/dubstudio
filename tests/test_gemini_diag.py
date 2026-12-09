"""Gemini model that keeps working when Google retires one, the Diagnóstico log, and translations that stay saved."""
import json

import pytest

from app import config, db, diag, errors, translator
from app.api import Api

from test_translator import Fake, payload


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data
        self.ok = status < 400
        self.text = json.dumps(data)
        self.headers = {}

    def json(self):
        return self._data


@pytest.fixture(autouse=True)
def own_log(tmp_path, monkeypatch):
    monkeypatch.setattr(diag, "log_file", lambda: tmp_path / "logs" / "erros.log")


OK = {"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]}, "finishReason": "STOP"}]}


@pytest.fixture
def gemini_key(profile, monkeypatch):
    monkeypatch.setattr(config, "get_secret", lambda name: "AIzaFAKE-test-key-000000000000" if name == "gemini_api_key" else "")
    for cache in (translator._gemini_levels, translator._gemini_spent, translator._gemini_extra):
        cache.clear()


def test_a_retired_model_saved_by_an_old_version_is_not_used(gemini_key):
    config.save_settings({"gemini_model": "gemini-2.5-flash"})
    assert config.load_settings()["gemini_model"] == translator.DEFAULT_GEMINI_MODEL
    assert translator.gemini_model() == translator.DEFAULT_GEMINI_MODEL
    config.save_settings({"gemini_model": ""})
    assert translator.gemini_model() == translator.DEFAULT_GEMINI_MODEL


def test_404_switches_to_a_model_the_key_has_and_saves_it(gemini_key, monkeypatch):
    config.save_settings({"gemini_model": "gemini-9-gone"})
    posted, listed = [], []

    def post(url, json=None, headers=None, timeout=None):
        posted.append(url.split("/models/")[1].split(":")[0])
        if "gemini-9-gone" in url:
            return Resp(404, {"error": {"code": 404, "message": "models/gemini-9-gone is not found for API version v1beta"}})
        return Resp(200, OK)

    def get(url, params=None, headers=None, timeout=None):
        listed.append(headers)
        return Resp(200, {"models": [
            {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.6-flash", "supportedGenerationMethods": ["generateContent", "countTokens"]},
            {"name": "models/text-embedding-9", "supportedGenerationMethods": ["embedContent"]}]})

    monkeypatch.setattr(translator.requests, "post", post)
    monkeypatch.setattr(translator.requests, "get", get)
    assert translator._gemini("s", "u", {}) == '{"ok": 1}'
    assert posted == ["gemini-9-gone", "gemini-3.6-flash"]
    assert config.load_settings()["gemini_model"] == "gemini-3.6-flash"  # next calls go straight to it
    assert "gemini-3.6-flash" in "\n".join(diag.tail())  # the switch is in the Diagnóstico log
    assert "x-goog-api-key" in listed[0]  # key in a header, never in the URL


def test_pick_gemini_model_without_a_preferred_one():
    assert translator.pick_gemini_model(["gemini-4.1-flash-lite", "gemini-4.2-flash", "gemini-4.2-flash-preview-x",
                                         "gemini-4.2-pro"]) == "gemini-4.2-flash"
    assert translator.pick_gemini_model(["text-embedding-9"]) is None


def test_model_that_refuses_thinking_level_is_asked_again_without_it(gemini_key, monkeypatch):
    bodies = []

    def post(url, json=None, headers=None, timeout=None):
        bodies.append(json["generationConfig"])
        if "thinkingConfig" in json["generationConfig"]:
            return Resp(400, {"error": {"message": "Unknown name \"thinkingLevel\" at 'generation_config.thinking_config'"}})
        return Resp(200, OK)

    monkeypatch.setattr(translator.requests, "post", post)
    translator._gemini("s", "u", {})
    assert [("thinkingConfig" in b) for b in bodies] == [True, False]


@pytest.mark.parametrize("status,message,extra,expected", [
    (400, "API key not valid. Please pass a valid API key.", "", "Chave do Gemini inválida"),
    (403, "Permission denied: Generative Language API has not been used in project", "", "recusou a chave"),
    (429, "Quota exceeded for metric", "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "limite grátis do dia"),
])
def test_gemini_errors_say_what_happened(gemini_key, monkeypatch, status, message, extra, expected):
    r = Resp(status, {"error": {"message": message, "details": extra}})
    monkeypatch.setattr(translator.requests, "post", lambda *a, **k: r)
    monkeypatch.setattr(translator.requests, "get", lambda *a, **k: Resp(200, {"models": []}))
    with pytest.raises(RuntimeError, match=expected):
        translator._gemini("s", "u", {})


DAILY = {"error": {"code": 429, "message": "You exceeded your current quota", "status": "RESOURCE_EXHAUSTED",
                   "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
MODELS = {"models": [{"name": f"models/{m}", "supportedGenerationMethods": ["generateContent"]}
                     for m in ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite")]}


def test_daily_quota_of_one_model_goes_on_with_another_until_it_comes_back(gemini_key, monkeypatch):
    posted, out = [], {"gemini-3.8-flash"}

    def post(url, json=None, headers=None, timeout=None):
        model = url.split("/models/")[1].split(":")[0]
        posted.append(model)
        return Resp(429, DAILY) if model in out else Resp(200, OK)

    monkeypatch.setattr(translator.requests, "post", post)
    monkeypatch.setattr(translator.requests, "get", lambda *a, **k: Resp(200, MODELS))
    assert translator._gemini("s", "u", {}) == '{"ok": 1}'
    assert posted == ["gemini-3.8-flash", "gemini-3.6-flash"]
    translator._gemini("s", "u", {})  # the next blocks go straight to the stand-in model
    assert posted[-1] == "gemini-3.6-flash"
    assert config.load_settings()["gemini_model"] == "gemini-3.8-flash"  # tomorrow the chosen one is used again
    assert "gemini-3.6-flash" in "\n".join(diag.tail())

    out.update({"gemini-3.6-flash", "gemini-3.5-flash-lite"})  # every model of the key is out for today
    with pytest.raises(RuntimeError, match="todos os modelos"):
        translator._gemini("s", "u", {})
    monkeypatch.setattr(translator, "_quota_day", lambda: "2099-01-01")  # a new day: back to the chosen model
    out.clear()
    translator._gemini("s", "u", {})
    assert posted[-1] == "gemini-3.8-flash"


def test_least_thinking_each_model_accepts(gemini_key, monkeypatch):
    levels = []

    def post(url, json=None, headers=None, timeout=None):
        level = json["generationConfig"].get("thinkingConfig", {}).get("thinkingLevel")
        levels.append(level)
        if level == "minimal":
            return Resp(400, {"error": {"message": "thinking level MINIMAL is not supported for this model"}})
        return Resp(200, OK)

    monkeypatch.setattr(translator.requests, "post", post)
    config.save_settings({"gemini_model": "gemini-3.5-flash-lite"})
    translator._gemini("s", "u", {})
    translator._gemini("s", "u", {})
    assert levels == ["minimal", "low", "low"]  # learned once
    config.save_settings({"gemini_model": "gemini-3.8-flash"})
    translator._gemini("s", "u", {})
    assert levels[-1] == "low"  # 3.8-flash has no "minimal": not even tried


def test_a_slow_answer_is_asked_again_and_is_not_called_no_internet(gemini_key, monkeypatch):
    import requests
    calls = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append(timeout)
        if len(calls) == 1:
            raise requests.ReadTimeout("Read timed out. (read timeout=180)")
        return Resp(200, OK)

    monkeypatch.setattr(translator.requests, "post", post)
    assert translator._gemini("s", "u", {}) == '{"ok": 1}' and len(calls) == 2

    def always_slow(*a, **k):
        raise requests.ReadTimeout("Read timed out. (read timeout=180)")

    monkeypatch.setattr(translator.requests, "post", always_slow)
    with pytest.raises(RuntimeError, match="demorou") as e:
        translator._gemini("s", "u", {})
    assert "conexão" not in errors.friendly(e.value)
    shown = errors.friendly(requests.ReadTimeout("HTTPSConnectionPool(host='x', port=443): Read timed out."))
    assert "demorou demais" in shown and "Sem conexão" not in shown


def test_errors_shown_go_to_the_log_without_keys_or_emails(profile):
    e = RuntimeError("falhou com key=AIzaSyD0123456789abcdefghijklmnop e sk-proj-abcdefghijklmnop1234 para ana.souza@gmail.com")
    shown = errors.friendly(e)
    errors.friendly(e)  # the same error shown twice is logged once
    text = "\n".join(diag.tail())
    assert text.count("a***@gmail.com") == 1 and "souza" not in text
    assert "AIzaSyD0123" not in text and "sk-proj-abc" not in text
    assert shown.startswith("falhou")


def test_diagnostics_report(profile, monkeypatch):
    monkeypatch.setattr(config, "get_secret", lambda name: "AIzaSecretValue000000000000000" if name == "gemini_api_key" else "")
    errors.friendly(RuntimeError("Gemini recusou o pedido (404, modelo gemini-2.5-flash)"))
    text = Api().diagnostics(["10:00:00 aviso: Tradução para Inglês não concluída"])
    assert "Versão" in text and "gemini sim" in text and "openai não" in text
    assert "404, modelo gemini-2.5-flash" in text and "Tradução para Inglês não concluída" in text
    assert "AIzaSecretValue" not in text


def test_translations_stay_saved_and_reopening_does_not_call_the_api(profile, monkeypatch):
    gem = Fake()
    gem.lines = lambda u, s: {"lines": [{"id": r["id"], "variants": [f"ok {r['id']}"]} for r in payload(u)]}
    monkeypatch.setitem(translator.CALLS, "gemini", gem)
    monkeypatch.setattr(config, "get_secret", lambda name: "k" if name == "gemini_api_key" else "")
    cid = db.save_creator({"name": "Ana", "cps": {"en": 15}})
    jid = db.create_job(cid, "Vídeo", "")
    segs = [{"id": i, "text": f"frase {i}", "start": i * 3.0, "end": i * 3.0 + 2.0} for i in (1, 2, 3)]
    db.update_job(jid, segments=segs, translations={"en": {}}, tr_src={}, parts_done={}, tr_notes={}, bible={})
    Api()._translate(jid, "en", None, False, lambda m: None)
    Api().save_translations(jid, "en", {"2": "editada à mão"})

    db.close()  # the app is closed and opened again
    gem.calls.clear()
    api = Api()
    job = api.get_job(jid)
    assert job["translations"]["en"] == {"1": "ok 1", "2": "editada à mão", "3": "ok 3"}
    assert api._translate(jid, "en", None, False, lambda m: None)["count"] == 0
    assert gem.calls == []  # nothing asked of the API: not even the video guide


def test_a_video_left_mid_preparation_shows_as_paused(profile):
    cid = db.save_creator({"name": "Ana"})
    jid = db.create_job(cid, "Vídeo", "")
    db.update_job(jid, status="traduzindo")
    api = Api()  # app reopened: nothing is being prepared
    assert api.get_job(jid)["status"] == "pausado"
    assert [j["status"] for j in api.list_jobs()] == ["pausado"]
