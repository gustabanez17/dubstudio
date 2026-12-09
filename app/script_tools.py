"""Free script + translation helpers: glossary fixes, timing budget, copy/paste blocks, exports.

Glossary format (one per line, in the creator's page):
    Minicraft => Minecraft       automatic correction applied to the transcript
    Clube Brookies => Clube Brookhaven
    Robux = moeda do Roblox, não traduzir      note passed along when copying for translation
"""
import re

from . import speech
from .languages import default_cps, names

# ---------------------------------------------------------------- glossary
def parse_glossary(text: str):
    fixes, notes = [], []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if "=>" in line:
            wrong, right = (p.strip() for p in line.split("=>", 1))
            if wrong:
                fixes.append((wrong, right))
        else:
            notes.append(line)
    return fixes, notes


def apply_glossary(segments, glossary_text):
    """Replace whole-word, case-insensitive matches. Returns (segments, number_of_changes)."""
    fixes, _ = parse_glossary(glossary_text)
    changes = 0
    out = []
    for s in segments:
        text = s["text"]
        for wrong, right in fixes:
            pat = re.compile(r"(?<!\w)" + re.escape(wrong) + r"(?!\w)", re.IGNORECASE)
            text, n = pat.subn(right, text)
            changes += n
        out.append({**s, "text": text})
    return out, changes


# ---------------------------------------------------------------- timing
def slots(segments):
    """ideal = how long the creator spoke; max = until the next phrase starts (the pause can be used)."""
    out = {}
    for i, s in enumerate(segments):
        if s.get("start") is None:  # script without video: estimate from the Portuguese text
            ideal = max(0.5, len(s["text"]) / 14.0)
            out[s["id"]] = {"ideal": round(ideal, 2), "max": round(ideal * 1.15, 2), "estimated": True}
            continue
        nxt = segments[i + 1].get("start") if i + 1 < len(segments) else None
        if nxt is None:
            nxt = s["end"] + 1.5
        ideal = max(0.3, s["end"] - s["start"])
        out[s["id"]] = {"ideal": round(ideal, 2), "max": round(max(ideal, nxt - s["start"] - 0.1), 2)}
    return out


def fit(text, slot, cps, lang=None):
    """Same rule as the UI (app.js fitOf): spoken time (app/speech.py) vs. the slot.
    A short line is fine (the voice ends a bit earlier); only a very short one is flagged, because
    it may have left something out. Lines are never padded to fill the time."""
    text = (text or "").strip()
    if not text:
        return {"status": "vazio", "label": "sem tradução"}
    est = speech.seconds(text, lang, cps)
    label = f"~{est:.1f}s de {slot['ideal']:.1f}s (máx {slot['max']:.1f}s)"
    if est > slot["max"]:
        return {"status": "vermelho", "label": label + " — passa do tempo: acelere a voz ou ajuste o corte"}
    if est > slot["ideal"] * 1.1:
        return {"status": "amarelo", "label": label + " — invade a pausa"}
    if est < slot["ideal"] * 0.5:
        return {"status": "amarelo", "label": label + " — bem curta: confira se não faltou nada"}
    return {"status": "verde", "label": label}


def cps_for(creator, lang):
    return float((creator or {}).get("cps", {}).get(lang) or default_cps(lang))


def _fmt_ts(t):
    m, s = divmod(t or 0, 60)
    return f"{int(m):02d}:{s:04.1f}"


# ---------------------------------------------------------------- exports
def _srt_ts(t):
    # round to whole milliseconds first, so 59.9996 becomes 00:01:00,000 and never 00:00:59,1000
    ms = int(round((t or 0) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def export_srt(segments, texts, path):
    blocks, n = [], 0
    for s in segments:
        t = texts.get(str(s["id"]), texts.get(s["id"], "")) if texts is not None else s["text"]
        if not t.strip():
            continue
        n += 1
        blocks.append(f"{n}\n{_srt_ts(s['start'])} --> {_srt_ts(s['end'])}\n{t.strip()}\n")
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(blocks))
    return path


def export_txt(segments, texts, path, title, lang_name):
    lines = [f"{title} — {lang_name}", ""]
    for s in segments:
        t = texts.get(str(s["id"]), "") if texts is not None else s["text"]
        lines.append(f"[{s['id']}] {_fmt_ts(s['start'])}  {t}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def export_docx(segments, texts, path, title, lang_name):
    import docx

    d = docx.Document()
    d.add_heading(f"{title} — {lang_name}", level=1)
    if texts is None:
        for s in segments:
            p = d.add_paragraph()
            p.add_run(f"[{_fmt_ts(s['start'])}] ").bold = True
            p.add_run(s["text"])
    else:
        table = d.add_table(rows=1, cols=3)
        table.style = "Table Grid"
        hdr = table.rows[0].cells
        hdr[0].text, hdr[1].text, hdr[2].text = "Tempo", "Português", lang_name
        for s in segments:
            row = table.add_row().cells
            row[0].text = f"#{s['id']}  {_fmt_ts(s['start'])}"
            row[1].text = s["text"]
            row[2].text = texts.get(str(s["id"]), "")
    d.save(path)
    return path
