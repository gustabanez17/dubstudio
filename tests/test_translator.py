"""The dubbing pipeline, with scripted fake AI engines (no network, no keys)."""
import json
import sys
import types

import pytest

from app import config, translator

CPS = 15.0


def item(i, ideal=2.0, mx=2.4, text=None):
    return {"id": i, "text": text or f"frase {i}", "ideal": ideal, "max": mx}


def payload(user):
    """The JSON list at the end of a request (lines to write or to review)."""
    return json.loads(user[user.rindex("\n[") + 1:])


class Fake:
    """One fake engine. Each handler gets (user, system) and returns a dict (or raises / returns raw text)."""

    def __init__(self):
        self.calls = []
        self.bible = lambda user, system: {"summary": "s", "tone": "t", "terms": [{"pt": "Robux", "tr": "Robux", "note": "n"}],
                                           "slang": [{"pt": "mano", "tr": "bro"}]}
        self.lines = lambda user, system: {"lines": [{"id": r["id"], "variants": [f"ok {r['id']}"]} for r in payload(user)]}
        self.review = lambda user, system: {"lines": [{"id": r["id"], "ok": True, "reason": ""} for r in payload(user)]}

    def __call__(self, system, user, schema):
        kind = {id(translator.BIBLE_SCHEMA): "bible", id(translator.LINES_SCHEMA): "lines",
                id(translator.REVIEW_SCHEMA): "review"}[id(schema)]
        self.calls.append((kind, user))
        r = getattr(self, kind)(user, system)
        return r if isinstance(r, str) else json.dumps(r)

    def of(self, kind):
        return [u for k, u in self.calls if k == kind]


@pytest.fixture
def engines(monkeypatch, profile):
    """Gemini translates, Claude reviews (both 'have keys')."""
    gem, cla = Fake(), Fake()
    monkeypatch.setitem(translator.CALLS, "gemini", gem)
    monkeypatch.setitem(translator.CALLS, "claude", cla)
    monkeypatch.setattr(config, "get_secret", lambda name: "k" if name in ("gemini_api_key", "anthropic_api_key") else "")
    return gem, cla


def run(items, **kw):
    kw.setdefault("cps", CPS)
    return translator.adapt(items, "en", {}, **kw)


# ---------------------------------------------------------------- engine choice
def test_auto_engines(profile, monkeypatch):
    keys = set()
    monkeypatch.setattr(config, "get_secret", lambda name: "k" if name in keys else "")
    assert translator.engine_name() is None and translator.review_engine_name() is None  # no Google fallback
    assert translator.engine_label() == "nenhuma IA configurada"
    keys.add("gemini_api_key")
    assert (translator.engine_name(), translator.review_engine_name()) == ("gemini", None)  # one engine: no self-review
    keys.add("anthropic_api_key")
    assert (translator.engine_name(), translator.review_engine_name()) == ("gemini", "claude")  # cross review
    assert "revisão: Claude" in translator.engine_label()
    keys.add("openai_api_key")
    assert (translator.engine_name(), translator.review_engine_name()) == ("openai", "gemini")  # ChatGPT first
    profile.save_settings({"translate_engine": "claude"})
    assert translator.review_engine_name() == "openai"
    profile.save_settings({"review_engine": "claude"})
    assert translator.review_engine_name() == "claude"  # chosen by hand: the same engine may review itself
    profile.save_settings({"review_engine": "off"})
    assert translator.review_engine_name() is None


def test_google_saved_by_old_versions_means_auto(profile, monkeypatch):
    monkeypatch.setattr(config, "get_secret", lambda name: "k" if name == "gemini_api_key" else "")
    profile.save_settings({"translate_engine": "google"})
    assert translator.engine_name() == "gemini"


def test_no_engine_says_what_to_configure(profile, no_secrets):
    with pytest.raises(RuntimeError, match="ChatGPT.*Gemini"):
        run([item(1)])


def test_engine_change_counts_on_the_next_try(profile, monkeypatch):
    """She picks another engine after an error: the next translation already uses it (nothing cached)."""
    keys = {"openai_api_key"}
    monkeypatch.setattr(config, "get_secret", lambda name: "k" if name in keys else "")
    gem, gpt = Fake(), Fake()
    monkeypatch.setitem(translator.CALLS, "gemini", gem)
    monkeypatch.setitem(translator.CALLS, "openai", gpt)
    profile.save_settings({"translate_engine": "gemini"})
    gem.lines = lambda u, s: (_ for _ in ()).throw(RuntimeError("O Gemini precisa de uma chave"))
    with pytest.raises(RuntimeError, match="Gemini"):
        run([item(1)])
    profile.save_settings({"translate_engine": "auto"})
    assert run([item(1)])["texts"] == {"1": "ok 1"} and gpt.calls


# ---------------------------------------------------------------- happy path
def test_full_pipeline_with_guide_and_whole_script(engines):
    gem, cla = engines
    script = [{"id": i, "text": f"frase {i}"} for i in range(1, 6)]
    chunks = []
    res = run([item(3), item(4)], script=script, context={"1": "line one"}, bible={"summary": "guia"},
              on_chunk=chunks.append)
    assert res == {"texts": {"3": "ok 3", "4": "ok 4"}, "issues": {}, "warning": ""}
    assert chunks == [{"3": "ok 3", "4": "ok 4"}]
    [user] = gem.of("lines")
    assert '"summary": "guia"' in user                     # the guide
    assert "  [5] frase 5" in user                          # the whole script, even lines after the chunk
    assert ">>[3] frase 3" in user                          # lines of this request are marked
    assert "=> line one" in user                            # what was already adapted
    assert [r["chars"] for r in payload(user)] == [30, 30]  # 2.0 s at 15 cps
    assert len(cla.of("review")) == 1 and not gem.of("review")  # the other company reviews


def test_build_bible_cleans_the_answer(engines):
    gem, _ = engines
    gem.bible = lambda u, s: {"summary": " s ", "tone": "t", "terms": [{"pt": "", "tr": "x", "note": ""}, {"pt": "GG", "tr": "GG", "note": ""}],
                              "slang": "nope"}
    assert translator.build_bible([{"id": 1, "text": "oi"}], "en", {"glossary": "Robux = moeda"}) == {
        "summary": "s", "tone": "t", "terms": [{"pt": "GG", "tr": "GG", "note": ""}], "slang": []}
    assert gem.calls[-1][1] == "Portuguese script:\noi"


def test_build_bible_failure_is_not_fatal(engines):
    gem, _ = engines
    gem.bible = lambda u, s: "não sei"
    assert translator.build_bible([{"id": 1, "text": "oi"}], "en", {}) == {}


# ---------------------------------------------------------------- structure check
def test_missing_lines_are_asked_again_alone(engines):
    gem, _ = engines
    answers = iter([{"lines": [{"id": "1", "variants": ["a"]}]}, {"lines": [{"id": "2", "variants": ["b"]}]}])
    gem.lines = lambda u, s: next(answers)
    res = run([item(1), item(2)])
    assert res["texts"] == {"1": "a", "2": "b"} and res["issues"] == {}
    assert [r["id"] for r in payload(gem.of("lines")[1])] == ["2"]


def test_lines_that_never_come_back_are_reported(engines):
    gem, _ = engines
    gem.lines = lambda u, s: {"lines": [{"id": "1", "variants": ["a"]}, {"id": "2", "variants": ["", "  "]}]}
    res = run([item(1), item(2)])
    assert res["texts"] == {"1": "a"}
    assert "não devolveu" in res["issues"]["2"]
    assert len(gem.of("lines")) == translator.MAX_TRIES


def test_broken_json_is_retried(engines):
    gem, _ = engines
    answers = iter(["desculpe", '```json\n{"lines": [{"id": "1", "variants": "único"}]}\n```'])
    gem.lines = lambda u, s: next(answers)
    assert run([item(1)])["texts"] == {"1": "único"}


def test_engine_errors_stop_the_translation(engines):
    gem, _ = engines

    def boom(u, s):
        raise RuntimeError("Limite grátis do Gemini atingido")

    gem.lines = boom
    with pytest.raises(RuntimeError, match="Limite"):
        run([item(1)])


# ---------------------------------------------------------------- timing
def test_picks_the_longest_version_that_fits(engines):
    gem, _ = engines
    gem.lines = lambda u, s: {"lines": [{"id": "1", "variants": ["x" * 50, "y" * 33, "z" * 20]}]}
    assert run([item(1)])["texts"] == {"1": "y" * 33}


def test_too_long_lines_get_shorter_versions(engines):
    gem, _ = engines
    answers = iter([{"lines": [{"id": "1", "variants": ["x" * 60]}]}, {"lines": [{"id": "1", "variants": ["curta e boa"]}]}])
    gem.lines = lambda u, s: next(answers)
    res = run([item(1)])
    assert res == {"texts": {"1": "curta e boa"}, "issues": {}, "warning": ""}
    second = gem.of("lines")[1]
    assert "TOO LONG" in second and payload(second)[0]["too_long"] == "x" * 60


def test_line_that_never_fits_is_reported_not_dropped(engines):
    gem, _ = engines
    gem.lines = lambda u, s: {"lines": [{"id": "1", "variants": ["x" * 60]}]}
    res = run([item(1)])
    assert res["texts"] == {"1": "x" * 60}
    assert "não coube no tempo" in res["issues"]["1"]
    assert len(gem.of("lines")) == 1 + translator.SHORTEN_ROUNDS


def test_short_lines_are_not_padded(engines):
    gem, _ = engines
    gem.lines = lambda u, s: {"lines": [{"id": "1", "variants": ["Oi."]}]}
    assert run([item(1, ideal=4.0, mx=5.0)]) == {"texts": {"1": "Oi."}, "issues": {}, "warning": ""}
    assert len(gem.of("lines")) == 1
    assert "NEVER add" in translator.ADAPT_SYSTEM


# ---------------------------------------------------------------- cross review
def test_rejected_lines_are_redone_with_the_reason(engines):
    gem, cla = engines
    verdicts = iter([{"lines": [{"id": "1", "ok": True, "reason": ""}, {"id": "2", "ok": False, "reason": "perdeu a piada"}]},
                     {"lines": [{"id": "2", "ok": True, "reason": ""}]}])
    cla.review = lambda u, s: next(verdicts)
    answers = iter([{"lines": [{"id": "1", "variants": ["um"]}, {"id": "2", "variants": ["dois"]}]},
                    {"lines": [{"id": "2", "variants": ["dois com piada"]}]}])
    gem.lines = lambda u, s: next(answers)
    res = run([item(1), item(2)])
    assert res == {"texts": {"1": "um", "2": "dois com piada"}, "issues": {}, "warning": ""}
    redo = payload(gem.of("lines")[1])
    assert redo == [{**redo[0], "id": "2", "current": "dois", "reviewer": "perdeu a piada"}]
    assert [r["id"] for r in payload(cla.of("review")[1])] == ["2"]  # only the redone line is reviewed again


def test_rejected_twice_keeps_the_new_version_and_reports(engines):
    gem, cla = engines
    cla.review = lambda u, s: {"lines": [{"id": "1", "ok": False, "reason": "soa traduzido"}]}
    answers = iter([{"lines": [{"id": "1", "variants": ["v1"]}]}, {"lines": [{"id": "1", "variants": ["v2"]}]}])
    gem.lines = lambda u, s: next(answers)
    res = run([item(1)])
    assert res["texts"] == {"1": "v2"} and res["issues"] == {"1": "revisão: soa traduzido"}


def test_review_failure_keeps_the_translation(engines):
    _, cla = engines

    def boom(u, s):
        raise RuntimeError("Chave do Claude inválida")

    cla.review = boom
    res = run([item(1), item(2)], chunk=1)
    assert res["texts"] == {"1": "ok 1", "2": "ok 2"}
    assert "Revisão não feita (Claude)" in res["warning"]
    assert len(cla.calls) == 1  # the reviewer is switched off for the rest of the video


def test_review_off(engines, profile):
    _, cla = engines
    profile.save_settings({"review_engine": "off"})
    run([item(1)])
    assert not cla.calls


# ---------------------------------------------------------------- parallel blocks and context
def test_blocks_run_in_parallel_and_all_come_back(engines, profile):
    import threading
    import time as _time

    gem, _ = engines
    live, peak, lock = [0], [0], threading.Lock()

    def slow(u, s):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        _time.sleep(0.05)
        with lock:
            live[0] -= 1
        return {"lines": [{"id": r["id"], "variants": [f"ok {r['id']}"]} for r in payload(u)]}

    gem.lines = slow
    chunks, msgs = [], []
    res = run([item(i) for i in range(1, 41)], chunk=5, on_chunk=chunks.append, progress=msgs.append)
    assert res["texts"] == {str(i): f"ok {i}" for i in range(1, 41)}
    assert 1 < peak[0] <= 4 and len(chunks) == 8  # 4 blocks at a time by default
    assert msgs[-1].endswith("40/40")
    profile.save_settings({"translate_parallel": 1})
    peak[0] = 0
    run([item(i) for i in range(1, 11)], chunk=5)
    assert peak[0] == 1


def test_an_engine_error_stops_every_block(engines):
    gem, _ = engines
    gem.lines = lambda u, s: (_ for _ in ()).throw(RuntimeError("sem crédito"))
    with pytest.raises(RuntimeError, match="sem crédito"):
        run([item(i) for i in range(1, 30)], chunk=3)



def test_script_window_for_small_context():
    script = [{"id": i, "text": "p" * 40} for i in range(1, 101)]
    block = translator._script_block(script, {}, {"50"}, 600)
    assert len(block) <= 620 and ">>[50]" in block
    assert block.startswith("(…)") and block.endswith("(…)")
    assert translator._script_block(script[:3], {}, {"1"}, 600).count("\n") == 2


# ---------------------------------------------------------------- Claude request
def test_claude_request(profile, monkeypatch):
    sent = {}

    class Resp:
        stop_reason = "end_turn"
        content = [types.SimpleNamespace(type="text", text='{"lines": []}')]

    class Messages:
        def create(self, **kw):
            sent.update(kw)
            return Resp()

    class Client:
        def __init__(self, api_key, max_retries):
            sent["key"] = api_key
            self.beta = types.SimpleNamespace(messages=Messages())

    fake = types.ModuleType("anthropic")
    fake.Anthropic = Client
    for name in ("AuthenticationError", "PermissionDeniedError", "NotFoundError", "RateLimitError", "APIStatusError",
                 "APIConnectionError"):
        setattr(fake, name, type(name, (Exception,), {}))
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setattr(config, "get_secret", lambda name: "sk-test" if name == "anthropic_api_key" else "")

    assert translator._claude("sys", "user", translator.LINES_SCHEMA) == '{"lines": []}'
    assert sent["model"] == "claude-opus-5-5" and sent["key"] == "sk-test"
    assert sent["output_config"]["format"] == {"type": "json_schema", "schema": translator.LINES_SCHEMA}
    assert sent["fallbacks"] == "default" and sent["betas"] == ["server-side-fallback-2026-07-01"]

    Resp.stop_reason = "refusal"
    with pytest.raises(translator.FormatError):
        translator._claude("sys", "user", translator.LINES_SCHEMA)


class _Resp:
    def __init__(self, status, data, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}
        self.text = str(data)

    def json(self):
        return self._data


def test_openai_request(profile, monkeypatch):
    sent = []
    answers = [_Resp(429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "0"}),
               _Resp(200, {"status": "completed", "output": [
                   {"type": "reasoning", "summary": []},
                   {"type": "message", "content": [{"type": "output_text", "text": '{"lines": []}'}]}]})]

    def post(url, json, headers, timeout):
        sent.append((url, json, headers))
        return answers.pop(0)

    monkeypatch.setattr(translator.requests, "post", post)
    monkeypatch.setattr(translator.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "get_secret", lambda name: "sk-test" if name == "openai_api_key" else "")
    assert translator._openai("sys", "user", translator.LINES_SCHEMA) == '{"lines": []}'
    url, body, headers = sent[-1]
    assert url == "https://api.openai.com/v1/responses" and headers["Authorization"] == "Bearer sk-test"
    assert body["model"] == "gpt-6.2-sol" and body["reasoning"] == {"effort": "low"}
    assert body["instructions"] == "sys" and body["input"] == "user"
    assert body["text"]["format"]["schema"] is translator.LINES_SCHEMA and body["text"]["format"]["strict"] is True
    assert len(sent) == 2  # the 429 was retried


@pytest.mark.parametrize("status,data,expected", [
    (401, {"error": {"code": "invalid_api_key"}}, "inválida"),
    (429, {"error": {"code": "insufficient_quota", "type": "insufficient_quota"}}, "Plus/Pro"),
    (404, {"error": {"code": "model_not_found"}}, "Modelo do ChatGPT"),
])
def test_openai_errors_say_what_to_do(profile, monkeypatch, status, data, expected):
    monkeypatch.setattr(translator.requests, "post", lambda *a, **k: _Resp(status, data))
    monkeypatch.setattr(config, "get_secret", lambda name: "sk-test")
    with pytest.raises(RuntimeError, match=expected):
        translator._openai("s", "u", {})


def test_openai_and_gemini_need_their_key(profile, no_secrets):
    with pytest.raises(RuntimeError, match="platform.openai.com"):
        translator._openai("s", "u", {})
    with pytest.raises(RuntimeError, match="aistudio.google.com"):
        translator._gemini("s", "u", {})


def test_claude_missing_from_old_installs(profile, monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)  # import fails like on an .exe built before this version
    with pytest.raises(RuntimeError, match="instalador|Setup"):
        translator._claude("s", "u", {})
