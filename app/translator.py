"""Dubbing translation: adapted to timing and slang, not literal.

Pipeline for one language (openai = ChatGPT, gemini, claude or ollama):
  1. Video guide ("bíblia"): one call reads the whole Portuguese script and writes a guide with summary, tone,
     terms, names and slang for the target language. Cached per script (see api._bible).
  2. Adaptation: every request carries the guide, the whole script (with the lines already adapted) and the
     lines to adapt now. Each line comes back in 2-3 versions, from most complete to shortest. Lines are
     written from the Portuguese, never padded to fill time.
  3. Structure check: every requested id must come back exactly once with text. Missing lines are asked
     again (only those); lines still missing are reported, never dropped silently.
  4. Timing in code: app/speech.py measures each version and picks the longest one that fits. When none
     fits, the model is asked for shorter ones (twice at most); what still doesn't fit is reported.
  5. Cross review: another engine (Claude <-> Gemini when both have keys) checks meaning, naturalness and
     the guide. Rejected lines are redone with the reviewer's reason, timed again and checked once more.
Blocks of lines run in parallel (settings "translate_parallel"), so a 10-minute video takes about as long as a
few blocks instead of all of them one after the other. There is no literal fallback (Google Translate was
removed: it does not adapt slang); with no engine configured, translating stops with what to configure.
"""
import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import requests

from . import config, speech
from .languages import names

PT_CPS = 14.0  # Brazilian Portuguese speaking rate, used when there is no video timing

ENGINES = ("openai", "gemini", "claude", "ollama")
AUTO_ORDER = ("openai", "gemini", "claude")  # "auto": the first one with a key
LABELS = {"openai": "ChatGPT", "gemini": "Gemini", "claude": "Claude", "ollama": "Ollama local"}
SECRET = {"openai": "openai_api_key", "gemini": "gemini_api_key", "claude": "anthropic_api_key"}
DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"
DEFAULT_OPENAI_MODEL = "gpt-6.2-sol"
NO_ENGINE = ("Nenhuma IA de tradução configurada. Em Configurações → Tradução adaptada, cole a chave do ChatGPT "
             "(platform.openai.com) ou a chave grátis do Gemini (aistudio.google.com/apikey).")
# models whose refusals can be re-run on another model by the API itself ("fallbacks")
_CLAUDE_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2"}

MAX_TRIES = 3        # structure check: asks for missing lines up to 2 more times
SHORTEN_ROUNDS = 2   # timing: asks for shorter versions up to 2 times


class FormatError(RuntimeError):
    """The model answered, but not in the expected shape (worth asking again)."""


def _has(engine):
    return engine == "ollama" or bool(config.get_secret(SECRET[engine]))


def engine_name():
    """The engine to translate with now (read on every call, so a changed setting counts on the next try).
    None when "auto" finds no key: adapt() then stops with NO_ENGINE."""
    eng = config.load_settings().get("translate_engine", "auto")
    if eng not in ENGINES:  # "auto", or "google" saved by older versions (Google Translate was removed)
        return next((e for e in AUTO_ORDER if _has(e)), None)
    return eng


def review_engine_name():
    """Who reviews. "auto": another engine with a key (a different company's model catches different mistakes);
    with a single engine there is no review, since the same model reviewing itself doubled the time for little gain."""
    eng = engine_name()
    choice = config.load_settings().get("review_engine", "auto")
    if choice == "off" or not eng:
        return None
    if choice in ENGINES:
        return choice
    return next((e for e in AUTO_ORDER if e != eng and _has(e)), None)


def engine_label():
    eng = engine_name()
    if not eng:
        return "nenhuma IA configurada"
    rev = review_engine_name()
    label = f"{LABELS[eng]} (adaptada)"
    if rev:
        label += f" · revisão: {LABELS[rev]}" + (" (mesmo motor)" if rev == eng else "")
    return label


# ------------------------------------------------------------------ engines
def _openai(system, user, schema):
    """ChatGPT through the OpenAI API (Responses API, plain HTTP: no extra library in the installed app).
    The API is billed apart from a ChatGPT Plus/Pro subscription: the key comes from platform.openai.com."""
    key = config.get_secret("openai_api_key")
    if not key:
        raise RuntimeError("Falta a chave da API do ChatGPT: crie em platform.openai.com → API keys e cole em "
                           "Configurações → Tradução adaptada.")
    s = config.load_settings()
    model = s.get("openai_model") or DEFAULT_OPENAI_MODEL
    body = {"model": model, "instructions": system, "input": user, "max_output_tokens": 16000,
            "reasoning": {"effort": s.get("openai_effort") or "low"},
            "text": {"format": {"type": "json_schema", "name": "resposta", "strict": True, "schema": schema}}}
    for attempt in range(4):
        try:
            r = requests.post("https://api.openai.com/v1/responses", json=body, timeout=300,
                              headers={"Authorization": f"Bearer {key}"})
        except requests.ConnectionError:
            raise RuntimeError("Sem conexão com a API do ChatGPT.") from None
        err = {}
        if r.status_code >= 400:
            try:
                err = r.json().get("error") or {}
            except ValueError:
                err = {}
        code = str(err.get("code") or err.get("type") or "")
        if r.status_code == 429 and "insufficient_quota" not in code and attempt < 3:
            time.sleep(min(float(r.headers.get("retry-after") or 10), 60))
            continue
        if r.status_code in (500, 502, 503) and attempt < 3:
            time.sleep(5)
            continue
        if r.status_code == 401:
            raise RuntimeError("Chave do ChatGPT inválida. Confira em Configurações → Tradução adaptada.")
        if "insufficient_quota" in code:
            raise RuntimeError("A conta da API do ChatGPT está sem crédito. A API é cobrada à parte da assinatura "
                               "ChatGPT Plus/Pro: adicione crédito em platform.openai.com → Billing.")
        if r.status_code == 404 or code == "model_not_found":
            raise RuntimeError(f"Modelo do ChatGPT não encontrado ou sem acesso: {model}. Confira o nome em "
                               "Configurações → Tradução adaptada.")
        if r.status_code == 429:
            raise RuntimeError("Limite de uso da API do ChatGPT atingido por agora. Tente de novo em alguns minutos.")
        if r.status_code >= 400:
            raise RuntimeError(f"ChatGPT recusou o pedido ({r.status_code}): {err.get('message') or r.text[:200]}")
        data = r.json()
        if data.get("status") == "incomplete":
            raise FormatError("resposta cortada no meio")
        texts = []
        for out in data.get("output") or []:
            for c in out.get("content") or [] if out.get("type") == "message" else []:
                if c.get("type") == "refusal":
                    raise FormatError("o ChatGPT recusou este trecho")
                if c.get("type") == "output_text":
                    texts.append(c.get("text") or "")
        return "".join(texts)
    raise RuntimeError("ChatGPT indisponível no momento.")


GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = config.DEFAULT_SETTINGS["gemini_model"]
# best first: when the chosen model is gone (Google retires them: gemini-2.5-flash answered 404 from Dec 2026),
# the app asks Google which models this key can use and takes the first of these, else the newest "flash"
GEMINI_PREFERRED = ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-flash-latest", "gemini-3.5-flash-lite",
                    "gemini-3.1-flash-lite", "gemini-2.5-flash-lite")
GEMINI_RETIRED = config.RETIRED_GEMINI
GEMINI_TIMEOUT = 180  # seconds for one answer; a slower one is asked again (Google is sometimes very slow)
_gemini_lock = threading.Lock()
_gemini_levels = {}   # model -> thinkingLevel it accepts ("minimal", "low" or None), learned from its 400s
_gemini_spent = {}    # model -> day (Pacific time) its free daily quota ran out; the quota is per model
_gemini_extra = {}    # day -> model used while the chosen one is out of quota that day


def _quota_day():
    """Google's free daily quota resets at midnight Pacific time (about 5h in Brasília)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    except Exception:  # noqa: BLE001 - no tz database (Windows without tzdata): Pacific standard time
        return (datetime.now(timezone.utc) - timedelta(hours=8)).date().isoformat()


def _spent(model):
    return _gemini_spent.get(model) == _quota_day()


def gemini_model():
    """The Gemini model to use: the one in Settings, unless it is a retired one saved by an older version."""
    m = (config.load_settings().get("gemini_model") or "").strip()
    return DEFAULT_GEMINI_MODEL if not m or m in GEMINI_RETIRED else m


def _active_gemini_model():
    """The chosen model, or the one standing in for it today when its free quota of the day is over."""
    m = gemini_model()
    if _spent(m):
        extra = _gemini_extra.get(_quota_day())
        if extra and not _spent(extra):
            return extra
    return m


def _gemini_error(r):
    try:
        return (r.json().get("error") or {}).get("message") or ""
    except ValueError:
        return r.text[:200]


def gemini_models(key):
    """Names of the models this key can generate text with (Google's list), newest first as Google sends them."""
    r = requests.get(f"{GEMINI_API}/models", params={"pageSize": 200}, headers={"x-goog-api-key": key}, timeout=30)
    if not r.ok:
        raise RuntimeError(f"Gemini: não deu para ver os modelos disponíveis ({r.status_code}): {_gemini_error(r)}")
    return [m["name"].split("/")[-1] for m in r.json().get("models") or []
            if "generateContent" in (m.get("supportedGenerationMethods") or [])]


def _version(name):
    return tuple(int(x) for x in re.findall(r"\d+", name.split("-")[1] if "-" in name else "")[:2]) or (0,)


def pick_gemini_model(available):
    """Best available model for translating: a preferred one, else the newest stable "flash" (not lite)."""
    for m in GEMINI_PREFERRED:
        if m in available:
            return m
    flash = [m for m in available if re.fullmatch(r"gemini-\d+(\.\d+)?-flash(-lite)?", m)]
    flash.sort(key=lambda m: (_version(m), not m.endswith("-lite")), reverse=True)
    return flash[0] if flash else None


def _switch_gemini_model(key, gone):
    """The model answered 404: choose another one this key has, save it in Settings and log the change."""
    from . import diag
    with _gemini_lock:
        current = gemini_model()
        if current != gone:  # another block already switched
            return current
        new = pick_gemini_model([m for m in gemini_models(key) if m != gone])
        if not new:
            raise RuntimeError(f"O modelo do Gemini {gone} não existe mais e a sua chave não tem outro modelo de "
                               "texto disponível. Confira em aistudio.google.com.")
        config.save_settings({"gemini_model": new})
        diag.note(f"Gemini: o modelo {gone} não existe mais (404); trocado sozinho para {new}.")
        return new


def _gemini_out_of_quota(key, model):
    """`model` used up its free requests of the day. Each model has its own daily quota, so the translation goes
    on with another model of the key until the quota comes back (not saved in Settings: tomorrow the chosen model
    is used again). -> the model to use now, or None when every one is out for today."""
    from . import diag
    with _gemini_lock:
        day = _quota_day()
        _gemini_spent[model] = day
        extra = _gemini_extra.get(day)
        if extra and not _spent(extra):  # another block already moved on
            return extra
        try:
            available = [m for m in gemini_models(key) if not _spent(m)]
        except Exception:  # noqa: BLE001 - can't list: try the usual ones
            available = [m for m in GEMINI_PREFERRED if not _spent(m)]
        new = pick_gemini_model(available)
        if not new:
            return None
        _gemini_extra[day] = new
        diag.note(f"Gemini: acabou a cota grátis do dia do {model}; seguindo com {new} até ela voltar (5h).")
        return new


def _thinking(model):
    """Least thinking the model accepts: translating doesn't need it, and thinking makes every answer slower."""
    if model.startswith("gemini-2."):
        return {"thinkingBudget": 0} if model.startswith("gemini-2.5-flash") and not model.endswith("-lite") else None
    if model not in _gemini_levels:  # gemini-3.8-flash, the 4.x and the "pro" ones have no "minimal"
        _gemini_levels[model] = "low" if re.search(r"gemini-(3\.8|[4-9])|pro", model) else "minimal"
    level = _gemini_levels[model]
    return {"thinkingLevel": level} if level else None


def _gemini_refused_level(model):
    """A 400 about thinking: one level more (minimal -> low), else no thinkingConfig at all."""
    _gemini_levels[model] = "low" if _gemini_levels.get(model) == "minimal" else None


def _gemini(system, user, schema):
    key = config.get_secret("gemini_api_key")
    if not key:
        raise RuntimeError("O Gemini precisa de uma chave (é grátis): crie em aistudio.google.com/apikey e cole em "
                           "Configurações → Tradução adaptada. Ou escolha outro motor lá.")
    model, switched, attempt, slow = _active_gemini_model(), False, 0, 0
    while True:
        gen = {"responseMimeType": "application/json", "temperature": 0.7}
        thinking = _thinking(model)
        if thinking:
            gen["thinkingConfig"] = thinking
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": gen}
        try:
            r = requests.post(f"{GEMINI_API}/models/{model}:generateContent", json=body,
                              headers={"x-goog-api-key": key}, timeout=GEMINI_TIMEOUT)
        except requests.Timeout:
            slow += 1
            if slow < 2:  # one slow answer happens; ask again
                continue
            raise RuntimeError(f"O Gemini ({model}) demorou mais de {GEMINI_TIMEOUT // 60} minutos para responder, duas "
                               "vezes. A internet está ok: o servidor do Google está lento agora. Tente de novo em "
                               "alguns minutos.") from None
        except requests.ConnectionError:
            raise RuntimeError("Sem conexão com o Gemini (internet).") from None
        msg = "" if r.ok else _gemini_error(r)
        daily = r.status_code == 429 and "PerDay" in r.text  # the day's free quota of this model is over
        if daily:
            nxt = _gemini_out_of_quota(key, model)
            if nxt:
                model, attempt = nxt, 0
                continue
        if r.status_code in (429, 500, 502, 503) and not daily and attempt < 3:  # per-minute limit or busy: wait
            attempt += 1
            m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
            time.sleep(min(int(m.group(1)) + 1 if m else 20, 60))
            continue
        if r.status_code == 404 and not switched:
            model, switched = _switch_gemini_model(key, model), True
            continue
        if r.status_code == 400 and "thinking" in msg.lower() and "thinkingConfig" in gen:
            _gemini_refused_level(model)
            continue
        if r.status_code in (400, 401, 403) and ("api key" in msg.lower() or "api_key" in msg.lower()):
            raise RuntimeError("Chave do Gemini inválida ou bloqueada. Crie outra em aistudio.google.com/apikey e cole "
                               f"em Configurações. (Google: {msg[:160]})")
        if r.status_code == 403:
            raise RuntimeError(f"O Google recusou a chave do Gemini (403): {msg[:200]}")
        if r.status_code == 404:
            raise RuntimeError(f"Modelo do Gemini não encontrado: {model}. Apague o campo Modelo do Gemini em "
                               f"Configurações para o app escolher sozinho. (Google: {msg[:160]})")
        if daily:
            raise RuntimeError("Acabou o limite grátis do dia do Gemini em todos os modelos da sua chave. Ele volta "
                               "por volta das 5h (Brasília); o que já foi traduzido fica salvo. Para não esperar, "
                               "escolha outro motor em Configurações → Tradução adaptada. "
                               f"(Google: {msg[:160]})")
        if r.status_code == 429:
            raise RuntimeError("Limite por minuto do Gemini atingido. Tente de novo em instantes ou use 1 ou 2 blocos "
                               f"ao mesmo tempo em Configurações → Tradução adaptada. (Google: {msg[:160]})")
        if r.status_code >= 400:
            raise RuntimeError(f"Gemini recusou o pedido ({r.status_code}, modelo {model}): {msg[:200]}")
        cand = (r.json().get("candidates") or [{}])[0]
        if cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
            raise FormatError("o Gemini bloqueou este trecho")
        if cand.get("finishReason") == "MAX_TOKENS":
            raise FormatError("resposta cortada no meio")
        parts = cand.get("content", {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _ollama(system, user, schema):
    s = config.load_settings()
    url = (s.get("ollama_url") or "http://localhost:11434").rstrip("/")
    try:
        r = requests.post(f"{url}/api/chat", timeout=900, json={
            "model": s.get("ollama_model") or "qwen2.5:7b", "stream": False, "format": schema,
            "options": {"temperature": 0.7, "num_ctx": 8192},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    except requests.ConnectionError:
        raise RuntimeError("O Ollama não está aberto neste PC (ollama.com).") from None
    r.raise_for_status()
    return r.json()["message"]["content"]


def _claude(system, user, schema):
    try:
        import anthropic
    except ImportError:  # .exe built before the Claude engine existed
        raise RuntimeError("Esta instalação ainda não tem o Claude: baixe e instale o Dubstudio-Setup.exe novo.") from None
    key = config.get_secret("anthropic_api_key")
    if not key:
        raise RuntimeError("Configure a chave da API do Claude em Configurações.")
    s = config.load_settings()
    model = s.get("claude_model") or DEFAULT_CLAUDE_MODEL
    extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if model in _CLAUDE_FALLBACK_MODELS else {}
    client = anthropic.Anthropic(api_key=key, max_retries=4)
    try:
        r = client.beta.messages.create(
            model=model, max_tokens=16000, system=system, messages=[{"role": "user", "content": user}],
            output_config={"effort": s.get("claude_effort") or "high",
                           "format": {"type": "json_schema", "schema": schema}},
            **extra)
    except anthropic.AuthenticationError:
        raise RuntimeError("Chave do Claude inválida. Confira em Configurações.") from None
    except anthropic.PermissionDeniedError:
        raise RuntimeError("A chave do Claude não tem permissão para este modelo.") from None
    except anthropic.NotFoundError:
        raise RuntimeError(f"Modelo do Claude não encontrado: {model}.") from None
    except anthropic.RateLimitError:
        raise RuntimeError("Limite de uso da API do Claude atingido por agora. Tente de novo em alguns minutos.") from None
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"Claude indisponível no momento ({e.status_code}).") from None
    except anthropic.APIConnectionError:
        raise RuntimeError("Sem conexão com a API do Claude.") from None
    if r.stop_reason == "refusal":
        raise FormatError("o Claude recusou este trecho")
    if r.stop_reason == "max_tokens":
        raise FormatError("resposta cortada no meio")
    return next((b.text for b in r.content if b.type == "text"), "")


CALLS = {"openai": _openai, "gemini": _gemini, "ollama": _ollama, "claude": _claude}


def _load_json(text):
    """The first JSON object in the reply (models sometimes wrap it in ```json fences or a sentence)."""
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise FormatError("a IA não respondeu em JSON")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise FormatError(f"JSON inválido ({e.msg})") from None
    if not isinstance(data, dict):
        raise FormatError("a IA não respondeu um objeto JSON")
    return data


def _ask(engine, system, user, schema):
    return _load_json(CALLS[engine](system, user, schema))


# ------------------------------------------------------------------ schemas
def _obj(props, required=None):
    return {"type": "object", "properties": props, "required": required or list(props), "additionalProperties": False}


_STR = {"type": "string"}
BIBLE_SCHEMA = _obj({
    "summary": _STR, "tone": _STR,
    "terms": {"type": "array", "items": _obj({"pt": _STR, "tr": _STR, "note": _STR})},
    "slang": {"type": "array", "items": _obj({"pt": _STR, "tr": _STR})},
})
LINES_SCHEMA = _obj({"lines": {"type": "array", "items": _obj({"id": _STR, "variants": {"type": "array", "items": _STR}})}})
REVIEW_SCHEMA = _obj({"lines": {"type": "array", "items": _obj({"id": _STR, "ok": {"type": "boolean"}, "reason": _STR})}})


# ------------------------------------------------------------------ prompts
def _lang(lang):
    return f"{names().get(lang, lang)} ({lang})"


def _creator_block(creator):
    from .script_tools import parse_glossary

    out = []
    if creator.get("name"):
        out.append(f"Creator: {creator['name']}.")
    if creator.get("style_notes"):
        out.append(f"Creator style: {creator['style_notes']}")
    _, notes = parse_glossary(creator.get("glossary", ""))
    if notes:
        out.append("Channel glossary (always follow): " + "; ".join(notes))
    return "\n".join(out)


BIBLE_SYSTEM = """You prepare the translation guide for dubbing a Brazilian YouTube video into {lang}.
Read the whole Portuguese script and write, in English:
- summary: what the video is about, in two sentences;
- tone: how the creator talks (energy, humor, audience, catchphrases) and how that should sound in {lang};
- terms: names of people, games, maps, items, brands and recurring expressions, with how the {lang} audience
  of this niche says them (keep the original when that is what they use), and a short note;
- slang: Brazilian slang and memes in the script, each with a natural {lang} equivalent a native YouTuber
  of the same niche would say.
Use only what is in the script. At most 25 terms and 25 slang entries.
{creator}
Answer only with JSON: {{"summary": "", "tone": "", "terms": [{{"pt": "", "tr": "", "note": ""}}], "slang": [{{"pt": "", "tr": ""}}]}}"""

ADAPT_SYSTEM = """You write the {lang} DUBBING script of a Brazilian YouTube video. Each line will be spoken by the
creator's cloned voice over the original video, so it must sound native and fit the time of the original line.

Rules:
1. Write each line fresh from the Portuguese: same meaning, energy, humor and personality, never word for word.
2. Follow the video guide: its terms, names, slang equivalents and tone. Brazilian slang becomes the natural
   {lang} equivalent; never leave Portuguese slang untranslated and never explain it.
3. Timing: each line has "chars" (characters that fit the time) and "max" (absolute limit). Give 2 or 3 versions,
   from the most complete to the shortest:
   - version 1: the natural adaptation, at most "chars" characters if possible;
   - version 2: about 20% shorter (fewer fillers, shorter synonyms);
   - version 3 (when it makes sense): the shortest one that keeps the essential meaning, names and facts.
   NEVER add words, reactions or ideas that are not in the Portuguese to make a line longer: a line shorter
   than "chars" is fine as it is.
4. Lines are consecutive pieces of the same speech: keep the flow with the lines around them (the full script
   is given), but translate each line only with its own content: never merge, split or move content between lines.
5. Return every requested id exactly once.
{creator}
Answer only with JSON: {{"lines": [{{"id": "12", "variants": ["version 1", "version 2", "version 3"]}}]}}"""

REVIEW_SYSTEM = """You are a senior reviewer of {lang} dubbing scripts made from Brazilian YouTube videos.
For each line under review, compare the {lang} line with its Portuguese line and the rest of the script, and check:
1. Meaning: nothing important was lost, added or changed (names, numbers, facts, jokes).
2. Naturalness: it sounds like a native {lang} YouTuber of the same niche; slang adapted, no translationese.
3. Guide: terms, names and tone follow the video guide; consistent with the neighbouring lines.
Do NOT judge length or timing: the app measures that. Approve lines that are good enough; reject only real problems.
For a rejected line, "reason" says in Brazilian Portuguese, in one short sentence, what is wrong and how to fix it.
{creator}
Answer only with JSON: {{"lines": [{{"id": "12", "ok": true, "reason": ""}}]}}"""


def _script_block(script, done, now, limit):
    """Whole script: [id] Portuguese, the adaptation already made under it, '>>' on the lines to write now.
    Long scripts are cut to a window around the lines of this request when the engine has a small context."""
    rows = []
    for s in script:
        k = str(s["id"])
        row = f"{'>>' if k in now else '  '}[{k}] {s['text']}"
        if done.get(k):
            row += f"\n      => {done[k]}"
        rows.append(row)
    if not limit or sum(len(r) + 1 for r in rows) <= limit:
        return "\n".join(rows)
    first = next((i for i, s in enumerate(script) if str(s["id"]) in now), 0)
    lo = hi = first
    size = len(rows[first])
    while True:
        grew = False
        for j in (lo - 1, hi + 1):
            if 0 <= j < len(rows) and size + len(rows[j]) + 1 <= limit:
                size += len(rows[j]) + 1
                lo, hi = min(lo, j), max(hi, j)
                grew = True
        if not grew:
            break
    return "(…)\n" * (lo > 0) + "\n".join(rows[lo:hi + 1]) + "\n(…)" * (hi < len(rows) - 1)


def _context_limit(engine):
    return 6000 if engine == "ollama" else 400_000


def _guide_text(bible):
    return json.dumps(bible, ensure_ascii=False, indent=1) if bible else "(no guide)"


def _lines_payload(items, cps, notes=None):
    out = []
    for i in items:
        row = {"id": str(i["id"]), "pt": i["text"], "seconds": round(i["ideal"], 1),
               "chars": max(4, round(i["ideal"] * cps)), "max": max(6, round(i["max"] * cps))}
        if notes and str(i["id"]) in notes:
            row.update(notes[str(i["id"])])
        out.append(row)
    return json.dumps(out, ensure_ascii=False, indent=1)


# ------------------------------------------------------------------ steps
def build_bible(script, lang, creator, engine=None):
    """script: [{id, text}] -> guide dict (empty when the engine can't make one: translation still works)."""
    engine = engine or engine_name()
    if engine not in ENGINES or not script:
        return {}
    text = "\n".join(s["text"] for s in script)
    if len(text) > _context_limit(engine):
        text = text[:_context_limit(engine)]
    system = BIBLE_SYSTEM.format(lang=_lang(lang), creator=_creator_block(creator or {}))
    for _ in range(2):
        try:
            data = _ask(engine, system, "Portuguese script:\n" + text, BIBLE_SCHEMA)
        except FormatError:
            continue
        return {
            "summary": str(data.get("summary", "")).strip(), "tone": str(data.get("tone", "")).strip(),
            "terms": [t for t in data.get("terms", []) if isinstance(t, dict) and t.get("pt")][:25],
            "slang": [t for t in data.get("slang", []) if isinstance(t, dict) and t.get("pt")][:25],
        }
    return {}


def bible_key(script, lang, creator, engine):
    raw = json.dumps([lang, engine, [s["text"] for s in script], (creator or {}).get("glossary", ""),
                      (creator or {}).get("style_notes", "")], ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _collect(engine, system, build_user, ids, schema, field, valid):
    """Ask until every id came back in valid shape (MAX_TRIES calls at most). Returns ({id: value}, missing)."""
    got, want = {}, [str(i) for i in ids]
    for _ in range(MAX_TRIES):
        missing = [i for i in want if i not in got]
        if not missing:
            break
        try:
            data = _ask(engine, system, build_user(missing), schema)
        except FormatError:
            continue
        for row in data.get("lines", []) if isinstance(data.get("lines"), list) else []:
            if not isinstance(row, dict):
                continue
            k = str(row.get("id", "")).strip()
            if k in missing and k not in got:
                v = valid(row.get(field), row)
                if v is not None:
                    got[k] = v
    return got, [i for i in want if i not in got]


def _valid_variants(v, row):
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return None
    clean = [x.strip() for x in v if isinstance(x, str) and x.strip()]
    return clean or None


def _valid_verdict(v, row):
    if not isinstance(v, bool):
        return None
    return {"ok": v, "reason": str(row.get("reason") or "").strip()}


class _Job:
    """One language of one video: everything the steps share."""

    def __init__(self, lang, creator, script, done, bible, cps, engine, reviewer, progress):
        self.lang, self.creator, self.script, self.done = lang, creator or {}, script, done
        self.bible, self.cps, self.engine, self.reviewer, self.progress = bible, cps, engine, reviewer, progress
        self.issues, self.warning = {}, ""
        self._lock = threading.Lock()  # blocks run in parallel: `done` grows while other blocks read it

    def written(self):
        """Snapshot of the lines already adapted (safe to read while other blocks are running)."""
        with self._lock:
            return dict(self.done)

    def add_written(self, texts):
        with self._lock:
            self.done.update(texts)

    def _user(self, items, header, notes=None):
        now = {str(i["id"]) for i in items}
        return (f"VIDEO GUIDE:\n{_guide_text(self.bible)}\n\n"
                f"FULL SCRIPT ('>>' marks the lines of this request; '=>' is the {_lang(self.lang)} already written):\n"
                f"{_script_block(self.script, self.written(), now, _context_limit(self.engine))}\n\n"
                f"{header}\n{_lines_payload(items, self.cps, notes)}")

    def write(self, items, header="LINES TO ADAPT:", notes=None):
        """-> {id: [versions]}; ids that never came back go to issues."""
        by_id = {str(i["id"]): i for i in items}
        system = ADAPT_SYSTEM.format(lang=_lang(self.lang), creator=_creator_block(self.creator))
        got, missing = _collect(self.engine, system,
                                lambda ids: self._user([by_id[k] for k in ids], header, notes),
                                list(by_id), LINES_SCHEMA, "variants", _valid_variants)
        for k in missing:
            self.issues[k] = "a IA não devolveu esta fala (tente ↻ readaptar)"
        return got

    def fit(self, items, versions):
        """Pick the version that fits; ask for shorter ones when none does. -> {id: text}."""
        by_id = {str(i["id"]): i for i in items}
        chosen = {}
        for rnd in range(SHORTEN_ROUNDS + 1):
            too_long = []
            for k, vs in versions.items():
                text, status = speech.pick(vs, by_id[k], self.lang, self.cps)
                chosen[k] = text
                if status == "vermelho":
                    too_long.append(k)
            if not too_long or rnd == SHORTEN_ROUNDS:
                break
            self.progress(f"Encurtando {len(too_long)} fala(s) que não couberam no tempo…")
            notes = {k: {"too_long": chosen[k], "now_chars": speech.spoken_length(chosen[k], self.lang)} for k in too_long}
            more = self.write([by_id[k] for k in too_long],
                              "LINES TOO LONG FOR THEIR TIME: rewrite each one shorter, at most \"max\" characters, "
                              "keeping names and the essential meaning (\"too_long\" is the current version):", notes)
            for k in too_long:
                self.issues.pop(k, None)  # a failed shortening keeps the previous version
                versions[k] = versions[k] + more.get(k, [])
        for k in versions:
            text = chosen[k]
            if speech.fits(text, by_id[k], self.lang, self.cps) == "vermelho":
                est = speech.seconds(text, self.lang, self.cps)
                self.issues[k] = f"não coube no tempo: ~{est:.1f}s para {by_id[k]['max']:.1f}s (encurte ou corte o vídeo)"
        return chosen

    def review(self, items, texts):
        """-> {id: reason} of the rejected lines (empty if review is off or failed)."""
        if not self.reviewer or not texts:
            return {}
        by_id = {str(i["id"]): i for i in items if str(i["id"]) in texts}
        system = REVIEW_SYSTEM.format(lang=_lang(self.lang), creator=_creator_block(self.creator))
        done = {**self.written(), **texts}

        def user(ids):
            rows = [{"id": k, "pt": by_id[k]["text"], "line": texts[k]} for k in ids]
            return (f"VIDEO GUIDE:\n{_guide_text(self.bible)}\n\n"
                    f"FULL SCRIPT ('>>' marks the lines under review):\n"
                    f"{_script_block(self.script, done, set(ids), _context_limit(self.reviewer))}\n\n"
                    f"LINES UNDER REVIEW:\n{json.dumps(rows, ensure_ascii=False, indent=1)}")

        try:
            verdicts, missing = _collect(self.reviewer, system, user, list(by_id), REVIEW_SCHEMA, "ok", _valid_verdict)
        except Exception as e:  # noqa: BLE001 - the translation is still good without the review
            self.warning = f"Revisão não feita ({LABELS[self.reviewer]}): {e}"
            self.reviewer = None
            return {}
        if missing:
            self.warning = f"O revisor não avaliou {len(missing)} fala(s)."
        return {k: v["reason"] or "o revisor reprovou sem dizer o motivo" for k, v in verdicts.items() if not v["ok"]}

    def chunk(self, part):
        """Adapt, time, review and redo one block of lines. -> {id: text}."""
        by_id = {str(i["id"]): i for i in part}
        texts = self.fit(part, self.write(part))
        rejected = self.review(part, texts)
        if rejected:
            self.progress(f"Refazendo {len(rejected)} fala(s) reprovada(s) pela revisão…")
            redo = [by_id[k] for k in rejected]
            notes = {k: {"current": texts[k], "reviewer": reason} for k, reason in rejected.items()}
            versions = self.write(redo, "A REVIEWER REJECTED THESE LINES: write new versions fixing the problem "
                                        "(\"reviewer\" says what is wrong, \"current\" is the rejected line):", notes)
            for k in rejected:
                self.issues.pop(k, None)
            new = self.fit(redo, versions) if versions else {}
            texts.update(new)
            still = self.review(redo, new)
            for k in rejected:
                if k in still:
                    self.issues[k] = "revisão: " + still[k]
                elif k not in new:
                    self.issues[k] = "revisão: " + rejected[k]
        return texts


def parallel_blocks(engine):
    """How many blocks of lines are sent at once. Ollama runs on this PC's own GPU: one at a time."""
    if engine == "ollama":
        return 1
    try:
        n = int(config.load_settings().get("translate_parallel") or 4)
    except (TypeError, ValueError):
        n = 4
    return max(1, min(n, 8))


def adapt(items, lang, creator, context=None, progress=lambda m: None, on_chunk=lambda d: None, chunk=12,
          script=None, bible=None, cps=None):
    """items: [{id, text, ideal, max}] (seconds) -> {"texts": {id: text}, "issues": {id: reason}, "warning": str}.
    script: every paragraph [{id, text}] (defaults to the items); context: {id: translation already made}.
    Blocks of `chunk` lines run in parallel; each one is saved (on_chunk) as soon as it is ready."""
    eng = engine_name()
    if not eng:
        raise RuntimeError(NO_ENGINE)
    cps = cps or 15.0
    script = script or [{"id": i["id"], "text": i["text"]} for i in items]
    done = {str(k): v for k, v in (context or {}).items() if v and v.strip()}
    out = {}
    job = _Job(lang, creator, script, done, bible or {}, cps, eng, review_engine_name(), progress)
    parts = [items[i:i + chunk] for i in range(0, len(items), chunk)]
    name = names().get(lang, lang)
    progress(f"Adaptando para {name}… 0/{len(items)}")
    with ThreadPoolExecutor(max_workers=min(parallel_blocks(eng), len(parts)) or 1) as pool:
        futures = {pool.submit(job.chunk, part): part for part in parts}
        try:
            for fut in as_completed(futures):
                texts = fut.result()  # an engine error (no key, no credit…) stops the whole translation
                out.update(texts)
                job.add_written(texts)
                on_chunk(texts)
                progress(f"Adaptando para {name}… {sum(len(p) for f, p in futures.items() if f.done())}/{len(items)}")
        except BaseException:
            for f in futures:
                f.cancel()  # blocks not started yet are dropped; the running ones finish and are discarded
            raise
    return {"texts": out, "issues": job.issues, "warning": job.warning}


def test():
    sample = "E aí galera, bora que hoje o vídeo tá insano!"
    res = adapt([{"id": 1, "text": sample, "ideal": 3.0, "max": 3.5}], "en", {}, cps=15.0)
    note = res["warning"] or next(iter(res["issues"].values()), "")
    return {"engine": engine_label(), "sample": res["texts"].get("1", ""), "note": note}
