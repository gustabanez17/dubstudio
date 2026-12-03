"""How long a line takes to say, measured in code (the AI never decides if a line fits).

The unit stays "characters per second", because that is what she calibrates per creator and language against
the real ElevenLabs audio (the closest thing to measuring the generated voice until the app makes the audio).
What changes is what counts as a character: text that is written short but spoken long is expanded first.
  "2026" is 4 characters but "twenty twenty-six" is said, "50%" is "fifty percent", "&" is "and".
ui/speech.js has the same rule for the traffic light; tests/test_speech.py keeps both in step.
"""
import re

# languages written without spaces: a digit is read as about one or two characters
_DENSE = {"ja", "zh", "ko", "th"}
_SYMBOLS = {"%": 7, "&": 3, "+": 4, "=": 5, "@": 2, "$": 6, "€": 4, "£": 5, "#": 6, "/": 3}
_DIGITS = re.compile(r"[0-9]+(?:[.,][0-9]+)*")
_SILENT = re.compile(r"[\s\"'“”‘’«»()\[\]{}*_~…]+")


def spoken_length(text, lang="en"):
    """Characters as they are spoken (digits and symbols expanded, quotes and repeated spaces ignored)."""
    text = (text or "").strip()
    if not text:
        return 0
    per_digit = 1.5 if lang in _DENSE else 4
    n = 0.0

    def number(m):
        nonlocal n
        n += len(re.sub(r"[^0-9]", "", m.group(0))) * per_digit
        return " "

    text = _DIGITS.sub(number, text)
    for sym, cost in _SYMBOLS.items():
        k = text.count(sym)
        if k:
            n += k * (cost if lang not in _DENSE else 2)
            text = text.replace(sym, " ")
    text = _SILENT.sub(" ", text).strip()
    return int(n + len(text) + 0.5)  # halves round up, like Math.round in speech.js


def seconds(text, lang, cps):
    return spoken_length(text, lang) / cps if cps else 0.0


def fits(text, slot, lang, cps):
    """'verde' fits the time, 'amarelo' goes into the pause after it, 'vermelho' is longer than the pause."""
    est = seconds(text, lang, cps)
    if est > slot["max"]:
        return "vermelho"
    if est > slot["ideal"] * 1.1:
        return "amarelo"
    return "verde"


def pick(variants, slot, lang, cps):
    """Longest (most complete) version that fits the time; failing that, the longest that fits the pause.
    Returns (text, status); with nothing fitting it returns the shortest version and 'vermelho'."""
    clean = [v.strip() for v in variants if isinstance(v, str) and v.strip()]
    if not clean:
        return "", "vazio"
    by_length = sorted(clean, key=lambda v: spoken_length(v, lang), reverse=True)
    for wanted in ("verde", "amarelo"):
        for v in by_length:
            if fits(v, slot, lang, cps) == wanted:
                return v, wanted
    return by_length[-1], "vermelho"
