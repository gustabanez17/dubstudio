import json

import pytest

from app import translator


def test_parse_json_tolerates_text_around_it():
    assert translator._parse_json('```json\n{"1": " Hello ", "2": 3}\n```') == {"1": "Hello", "2": "3"}


def test_parse_json_rejects_non_json():
    with pytest.raises(RuntimeError):
        translator._parse_json("desculpe, não consegui")


def test_extra_uses_notes_not_fixes():
    extra = translator._extra({"name": "Ana", "style_notes": "fala rápido",
                               "glossary": "Minicraft => Minecraft\nRobux = moeda do Roblox"})
    assert "Creator: Ana." in extra and "fala rápido" in extra
    assert "Robux = moeda do Roblox" in extra
    assert "Minicraft" not in extra


def test_user_prompt_has_context_and_budget():
    items = [{"id": 5, "text": "Bora!", "seconds": 1.04, "chars": 15, "max": 20}]
    prompt = translator._user_prompt(items, [{"pt": "Oi", "tr": "Hi"}])
    assert "- Oi  =>  Hi" in prompt
    payload = json.loads(prompt.split("Lines to adapt:\n", 1)[1])
    assert payload == [{"id": "5", "pt": "Bora!", "seconds": 1.0, "chars": 15, "max": 20}]


def item(i, chars):
    return {"id": i, "text": f"frase {i}", "seconds": chars / 15, "chars": chars, "max": int(chars * 1.2)}


@pytest.fixture
def fake_ai(monkeypatch):
    """Replace Gemini with a scripted list of replies; records every call."""
    calls, replies = [], []
    monkeypatch.setattr(translator, "engine_name", lambda: "gemini")

    def call(system, user):
        calls.append((system, user))
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return json.dumps(r)

    monkeypatch.setattr(translator, "_gemini", call)
    return calls, replies


def test_adapt_chunks_and_context(fake_ai):
    calls, replies = fake_ai
    items = [item(1, 10), item(2, 10), item(3, 10)]
    replies += [{"1": "a" * 10, "2": "b" * 10}, {"3": "c" * 10}]
    chunks = []
    out = translator.adapt(items, "en", {}, on_chunk=chunks.append, chunk=2)
    assert out == {"1": "a" * 10, "2": "b" * 10, "3": "c" * 10}
    assert len(calls) == 2 and len(chunks) == 2
    assert "English" in calls[0][0] or "(en)" in calls[0][0]
    assert "frase 2  =>  " + "b" * 10 in calls[1][1]  # second chunk sees the previous lines


def test_adapt_retries_lines_that_miss_the_timing(fake_ai):
    calls, replies = fake_ai
    items = [item(1, 20), item(2, 20)]
    replies += [{"1": "x" * 20, "2": "curta"}, {"2": "y" * 20, "99": "id que não existe"}]
    out = translator.adapt(items, "en", {})
    assert out == {"1": "x" * 20, "2": "y" * 20}
    assert len(calls) == 2
    assert "id 2:" in calls[1][1] and "id 1:" not in calls[1][1]


def test_adapt_keeps_first_version_when_retry_fails(fake_ai):
    _, replies = fake_ai
    replies += [{"1": "curta"}, RuntimeError("Gemini fora do ar")]
    assert translator.adapt([item(1, 20)], "en", {}) == {"1": "curta"}


def test_adapt_ignores_ids_that_were_not_asked(fake_ai):
    _, replies = fake_ai
    replies += [{"1": "z" * 10, "7": "intrusa"}]
    assert translator.adapt([item(1, 10)], "en", {}) == {"1": "z" * 10}


def test_adapt_google_is_literal(monkeypatch):
    monkeypatch.setattr(translator, "engine_name", lambda: "google")
    monkeypatch.setattr(translator, "literal", lambda text, lang: f"{lang}:{text}")
    out = translator.adapt([item(1, 10), item(2, 10)], "es", {})
    assert out == {"1": "es:frase 1", "2": "es:frase 2"}


def test_engine_auto_without_key_is_google(profile, no_secrets):
    assert translator.engine_name() == "google"
