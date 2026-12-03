"""Give each script paragraph the time range where it is spoken in the video.

The video's words come from Whisper with timestamps; the script (pasted or edited) is matched to them
word by word, so a corrected Word script still lines up with the audio.
"""
import re
import unicodedata
from difflib import SequenceMatcher

from .translator import PT_CPS


def _norm(w):
    w = unicodedata.normalize("NFKD", w.lower())
    w = "".join(c for c in w if not unicodedata.combining(c))
    return re.sub(r"[^\w]", "", w)


def split_paragraphs(text):
    return [p.strip() for p in re.split(r"\n+", text or "") if p.strip()]


def align(paragraphs, words):
    """paragraphs: [str]; words: [[start, end, word]] -> [(start, end)] (None if it can't be placed)."""
    a, owner = [], []
    for pi, p in enumerate(paragraphs):
        for tok in p.split():
            n = _norm(tok)
            if n:
                a.append(n)
                owner.append(pi)
    b = [_norm(w[2]) for w in words]
    times = [None] * len(a)
    sm = SequenceMatcher(None, a, b, autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            times[blk.a + k] = words[blk.b + k]
    spans = []
    for pi in range(len(paragraphs)):
        hit = [times[i] for i in range(len(a)) if owner[i] == pi and times[i]]
        spans.append((hit[0][0], hit[-1][1]) if hit else None)
    return _fill(spans, paragraphs)


def _fill(spans, paragraphs):
    """Place unmatched paragraphs between their neighbours, proportionally to text length; keep order."""
    out = list(spans)
    i = 0
    while i < len(out):
        if out[i] is not None:
            i += 1
            continue
        j = i
        while j < len(out) and out[j] is None:
            j += 1
        lo = out[i - 1][1] if i > 0 else 0.0
        hi = out[j][0] if j < len(out) else None
        lens = [max(1, len(paragraphs[k])) for k in range(i, j)]
        if hi is None or hi <= lo:
            hi = lo + sum(lens) / PT_CPS
        t = lo
        for k, ln in zip(range(i, j), lens):
            d = (hi - lo) * ln / sum(lens)
            out[k] = (t, t + d)
            t += d
        i = j
    # never overlap the next paragraph
    for k in range(len(out) - 1):
        s, e = out[k]
        if e > out[k + 1][0]:
            out[k] = (s, max(s + 0.3, out[k + 1][0]))
    return [(round(s, 3), round(e, 3)) for s, e in out]


def restructure(old_segments, new_texts, words=None):
    """Turn edited paragraph texts back into segments, keeping ids (and translations) of paragraphs
    that survived, and recomputing times for the ones that changed."""
    old_texts = [s["text"] for s in old_segments]
    next_id = max([s["id"] for s in old_segments] or [0]) + 1
    new = []
    sm = SequenceMatcher(None, old_texts, new_texts, autojunk=False)
    timed = any(s.get("start") is not None for s in old_segments)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        olds = old_segments[i1:i2]
        texts = new_texts[j1:j2]
        if tag == "equal":
            new.extend(dict(s) for s in olds)
            continue
        if not texts:
            continue
        # keep ids pairwise for edited paragraphs, new ids for extra ones
        ids = [s["id"] for s in olds[:len(texts)]]
        while len(ids) < len(texts):
            ids.append(next_id)
            next_id += 1
        # time range of the old paragraphs, split by text length (refined below when words exist)
        rng = None
        if timed and olds and olds[0].get("start") is not None:
            rng = (olds[0]["start"], olds[-1]["end"])
        total = sum(max(1, len(t)) for t in texts)
        t = rng[0] if rng else None
        for sid, txt in zip(ids, texts):
            seg = {"id": sid, "text": txt, "start": None, "end": None, "changed": True}
            if rng:
                d = (rng[1] - rng[0]) * max(1, len(txt)) / total
                seg["start"], seg["end"] = round(t, 3), round(t + d, 3)
                t += d
            new.append(seg)
    if words and any(s.get("changed") for s in new):
        spans = align([s["text"] for s in new], words)
        for s, (a, b) in zip(new, spans):
            if s.get("changed") or s.get("start") is None:
                s["start"], s["end"] = a, b
    elif timed:
        # paragraphs inserted where there was nothing to inherit: place them after the previous one
        for k, s in enumerate(new):
            if s.get("start") is None:
                prev_end = new[k - 1]["end"] if k else 0.0
                s["start"], s["end"] = prev_end, round(prev_end + len(s["text"]) / PT_CPS, 3)
    for s in new:
        s.pop("changed", None)
    return new
