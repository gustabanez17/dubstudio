"""Dubbing translation: adapted to timing and slang, not literal.

Engines (all free):
  gemini  - Google AI Studio free API key. Best quality; does the real adaptation.
  ollama  - local model on her PC (ollama.com), offline. Slower, weaker on a 6 GB GPU.
  google  - Google Translate without a key. Literal only (fallback when nothing is configured).
"auto" picks gemini when a key exists, otherwise google.
"""
import json
import re
import time

import requests

from . import config
from .languages import names

PT_CPS = 14.0  # Brazilian Portuguese speaking rate, used when there is no video timing


def engine_name():
    s = config.load_settings()
    eng = s.get("translate_engine", "auto")
    if eng == "auto":
        return "gemini" if config.get_secret("gemini_api_key") else "google"
    return eng


def engine_label():
    return {"gemini": "Gemini (adaptada)", "ollama": "Ollama local (adaptada)",
            "google": "Google Tradutor (literal)"}[engine_name()]


# ------------------------------------------------------------------ prompt
SYSTEM = """You adapt Brazilian YouTube videos for DUBBING into {lang}. The new line will be spoken by the
creator's cloned voice over the original video, so it must sound native AND last the same time as the original.

Rules:
1. ADAPT, never translate word for word. Keep meaning, energy, humor and the creator's personality.
2. Brazilian slang, memes and catchphrases ("mano", "tipo assim", "véi", "caraca", "bora", "tá ligado", "mó", "zoeira"...)
   become the natural equivalent slang a native {lang} YouTuber of the same niche would say. Never leave
   Portuguese slang untranslated and never explain it.
3. TIMING: each line has "chars" (target length) and "max". Your line must have about "chars" characters
   (within ±10%) and never more than "max".
   - If the natural adaptation is too short, complement it with natural words that fit the moment
     (interjections, intensifiers, tag phrases, a short reaction) so it fills the same time. Never invent facts.
   - If it is too long, condense: drop fillers, use shorter synonyms, merge ideas.
4. Keep names of people, games, maps, items and brands as the {lang} gaming community uses them.
5. Lines are consecutive pieces of the same speech: keep the flow between them.
6. Output ONLY a JSON object mapping each id (string) to the adapted line. No notes.
{extra}"""


def _extra(creator):
    from .script_tools import parse_glossary

    out = []
    if creator.get("name"):
        out.append(f"Creator: {creator['name']}.")
    if creator.get("style_notes"):
        out.append(f"Creator style: {creator['style_notes']}")
    _, notes = parse_glossary(creator.get("glossary", ""))
    if notes:
        out.append("Channel glossary: " + "; ".join(notes))
    return "\n".join(out)


def _user_prompt(items, context):
    payload = [{"id": str(i["id"]), "pt": i["text"], "seconds": round(i["seconds"], 1),
                "chars": i["chars"], "max": i["max"]} for i in items]
    head = ""
    if context:
        head = "Previous lines, already adapted (context only, do not output them):\n" + "\n".join(
            f"- {c['pt']}  =>  {c['tr']}" for c in context) + "\n\n"
    return head + "Lines to adapt:\n" + json.dumps(payload, ensure_ascii=False, indent=1)


def _parse_json(text):
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise RuntimeError("A IA respondeu num formato inesperado.")
    return {str(k): str(v).strip() for k, v in json.loads(m.group(0)).items()}


# ------------------------------------------------------------------ engines
def _gemini(system, user):
    key = config.get_secret("gemini_api_key")
    if not key:
        raise RuntimeError("Configure a chave grátis do Gemini em Configurações.")
    model = config.load_settings().get("gemini_model") or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7}}
    for attempt in range(4):
        r = requests.post(url, json=body, headers={"x-goog-api-key": key}, timeout=120)
        if r.status_code in (429, 503) and attempt < 3:
            wait = 20
            m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
            if m:
                wait = int(m.group(1)) + 1
            time.sleep(min(wait, 60))
            continue
        if r.status_code == 400 and "API key" in r.text:
            raise RuntimeError("Chave do Gemini inválida. Confira em Configurações.")
        if r.status_code == 429:
            raise RuntimeError("Limite grátis do Gemini atingido por agora. Tente de novo em alguns minutos.")
        r.raise_for_status()
        cand = (r.json().get("candidates") or [{}])[0]
        parts = cand.get("content", {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts)
    raise RuntimeError("Gemini indisponível no momento.")


def _ollama(system, user):
    s = config.load_settings()
    url = (s.get("ollama_url") or "http://localhost:11434").rstrip("/")
    try:
        r = requests.post(f"{url}/api/chat", timeout=600, json={
            "model": s.get("ollama_model") or "qwen2.5:7b", "stream": False, "format": "json",
            "options": {"temperature": 0.7},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    except requests.ConnectionError:
        raise RuntimeError("O Ollama não está aberto neste PC (ollama.com).") from None
    r.raise_for_status()
    return r.json()["message"]["content"]


GT_CODES = {"zh": "zh-CN", "pt-PT": "pt", "fil": "tl", "no": "no"}


def literal(text, lang):
    """Google Translate without a key (literal)."""
    if not text.strip():
        return ""
    r = requests.get("https://translate.googleapis.com/translate_a/single", timeout=30, params={
        "client": "gtx", "sl": "pt", "tl": GT_CODES.get(lang, lang), "dt": "t", "q": text})
    r.raise_for_status()
    return "".join(part[0] for part in r.json()[0] if part and part[0]).strip()


# ------------------------------------------------------------------ public
def adapt(items, lang, creator, context=None, progress=lambda m: None, on_chunk=lambda d: None, chunk=18):
    """items: [{id, text, seconds, chars, max}] -> {id(str): adapted text}."""
    eng = engine_name()
    out = {}
    if eng == "google":
        for n, it in enumerate(items, 1):
            progress(f"Traduzindo {n}/{len(items)}…")
            out[str(it["id"])] = literal(it["text"], lang)
            if n % 10 == 0 or n == len(items):
                on_chunk(dict(out))
        return out

    call = _gemini if eng == "gemini" else _ollama
    system = SYSTEM.format(lang=names().get(lang, lang) + f" ({lang})", extra=_extra(creator or {}))
    ctx = list(context or [])[-3:]
    by_id = {str(i["id"]): i for i in items}
    for start in range(0, len(items), chunk):
        part = items[start:start + chunk]
        progress(f"Adaptando para {names().get(lang, lang)}… {start + len(part)}/{len(items)}")
        res = _parse_json(call(system, _user_prompt(part, ctx)))
        # second pass for lines that missed the time budget by a lot
        bad = [i for i in part if str(i["id"]) in res and not (0.8 * i["chars"] <= len(res[str(i["id"])]) <= i["max"])]
        if bad:
            fix = "These lines missed the timing. Rewrite them to hit the target length.\n" + "\n".join(
                f'id {i["id"]}: has {len(res[str(i["id"])])} chars, needs about {i["chars"]} (max {i["max"]}). '
                f'Current: "{res[str(i["id"])]}"  Original PT: "{i["text"]}"' for i in bad)
            try:
                res.update({k: v for k, v in _parse_json(call(system, fix)).items() if k in by_id})
            except Exception:  # noqa: BLE001 - keep the first version
                pass
        chunk_out = {k: v for k, v in res.items() if k in by_id}
        out.update(chunk_out)
        on_chunk(chunk_out)
        ctx = [{"pt": by_id[k]["text"], "tr": v} for k, v in list(chunk_out.items())[-3:]]
    return out


def test():
    eng = engine_name()
    if eng == "google":
        return {"engine": engine_label(), "sample": literal("E aí galera, bora que hoje o vídeo tá insano!", "en")}
    res = adapt([{"id": 1, "text": "E aí galera, bora que hoje o vídeo tá insano!", "seconds": 3.0, "chars": 45, "max": 52}],
                "en", {})
    return {"engine": engine_label(), "sample": res.get("1", "")}
