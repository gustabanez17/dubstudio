"""Dubbed video: the voices she made in ElevenLabs (one audio per paragraph) put over the video, without the original sound.

How it is put together (ideas taken from open-source tools: pyvideotrans, ThioJoe's Auto-Synced-Translated-Dubs,
VideoLingo, ffmpeg-skill, claude-shorts and ghost-editor):
  1. Each audio has the silence at its start and end cut (ElevenLabs adds some), so the voice starts with the speech,
     and every voice is brought to the same level (clips made on different days come out louder or softer).
  2. The video is cut at the start of every paragraph: a piece runs from where the creator starts talking to where
     the next paragraph starts (the pause after the speech belongs to it). If asked, a long pause after the voice is
     cut out of the video (a short breath is kept), so the dubbed video doesn't sit silent.
  3. A voice that fits its piece just plays there. A longer one (the translation is complete, so it can run over)
     is first sped up a little (at most `max_speed`, 15% by default: more than that sounds rushed); whatever still
     doesn't fit makes the video of that piece last longer: slowed down up to half speed, then the last frame held.
  4. The pieces are encoded, joined and measured again (setpts is not exact to the millisecond, and errors add up
     over a long video), and each voice is placed where its piece really starts in the new video.
  5. The video keeps no original audio (no Portuguese anywhere): only the voices, and, if chosen, a music bed that
     goes down while someone talks. The loudness is measured and set to YouTube's -14 LUFS in two passes.
  6. Optional finish: captions burned in (three styles, the word being said lit up), vertical 9:16 for Shorts with
     the blurred video behind, and a .srt that matches the new timing. Then the result is checked.
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from . import media

SR = media.SR
SILENCE_DB = -42      # below this a 10 ms frame counts as silence
MAX_SPEED = 0.15      # the voice is sped up at most 15% (setting "dub_max_speed")
MAX_SLOW = 2.0        # the video is slowed down at most to half speed; then the last frame is held
GAP = 0.12            # breath after a voice that needed more time than its piece had
FRAME = 0.01
KEEP_PAUSE = 0.35     # when long pauses are cut, this much stays after the voice (a breath, not a jump cut)
VOICE_DB = -20.0      # every voice is brought to this level (RMS of the speech), at most 12 dB up or down
LUFS, TRUE_PEAK, LRA = -14.0, -1.0, 11.0   # YouTube / streaming loudness
DUCK_DB = 12.0        # the music goes this much down while a voice plays
VERTICAL = (1080, 1920)
SHORTS_MAX = 180      # YouTube Shorts accept up to 3 minutes


def _frames_db(pcm, sr=SR):
    n = int(sr * FRAME)
    k = len(pcm) // n
    if not k:
        return np.array([], dtype=np.float32)
    rms = np.sqrt(np.mean(pcm[:k * n].reshape(k, n) ** 2, axis=1)) + 1e-9
    return 20 * np.log10(rms)


def trim_silence(pcm, sr=SR, keep=0.04):
    """The audio without the silence at its start and end (a few ms are kept so the first sound isn't clipped)."""
    loud = np.nonzero(_frames_db(pcm, sr) > SILENCE_DB)[0]
    if not len(loud):
        return pcm[:0]
    n = int(sr * FRAME)
    return pcm[max(0, loud[0] * n - int(keep * sr)):min(len(pcm), (loud[-1] + 1) * n + int(keep * sr))]


def level_gain(pcm, sr=SR):
    """Gain (linear) that brings the speech of this voice to VOICE_DB, without clipping its peaks."""
    db = _frames_db(pcm, sr)
    speech = db[(db > SILENCE_DB) & (db > db.max(initial=-200) - 20)]   # the speech, not the breaths between words
    if not len(speech):
        return 1.0
    rms = 10 * np.log10(np.mean(10 ** (speech / 10)))
    gain = 10 ** (float(np.clip(VOICE_DB - rms, -12, 12)) / 20)
    peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
    if peak * gain > 0.97:
        gain = 0.97 / peak
    return gain


def split_by_pauses(pcm, parts, sr=SR, min_pause=0.25):
    """One audio with several paragraphs read one after the other -> `parts` audios, cut in the middle of the
    `parts - 1` longest pauses (ElevenLabs pauses longer between paragraphs than inside a sentence)."""
    pcm = trim_silence(pcm, sr)
    if parts <= 1:
        return [pcm]
    quiet = _frames_db(pcm, sr) <= SILENCE_DB
    runs, i = [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if (j - i) * FRAME >= min_pause:
                runs.append((j - i, i, j))
            i = j
        else:
            i += 1
    if len(runs) < parts - 1:
        raise ValueError(f"O áudio tem {len(runs) + 1} trecho(s) separados por pausa e faltam {parts} parágrafos. "
                         "Anexe um áudio por parágrafo, ou gere de novo com uma linha em branco entre eles.")
    cuts = sorted(int((a + b) / 2 * sr * FRAME) for _, a, b in sorted(runs, reverse=True)[:parts - 1])
    bounds = [0] + cuts + [len(pcm)]
    return [trim_silence(pcm[bounds[k]:bounds[k + 1]], sr) for k in range(parts)]


def plan(segments, duration, voices, max_speed=MAX_SPEED, tighten=0.0):
    """segments: [{id, start}] in order; voices: {id: seconds of voice (silence already cut)}.
    tighten: a pause after the voice longer than this (seconds) is cut down to KEEP_PAUSE (0 = keep every pause).
    -> pieces of the original video [{a, b, id, need, tempo, cut}]: piece [a, b) must last `need` seconds in the new
    video and its voice is played `tempo` times faster (1 = as it is); `cut` seconds after b were left out."""
    timed = [s for s in segments if s.get("start") is not None]
    pieces = []
    if timed and timed[0]["start"] > 0.05:
        pieces.append({"a": 0.0, "b": timed[0]["start"], "id": None, "need": timed[0]["start"], "tempo": 1.0, "cut": 0.0})
    for i, s in enumerate(timed):
        a = s["start"]
        b = timed[i + 1]["start"] if i + 1 < len(timed) else duration
        b = max(b, a + 0.05)
        room, voice = b - a, voices.get(str(s["id"]))
        tempo, need, cut = 1.0, room, 0.0
        if voice and voice > room:
            tempo = min(voice / room, 1 + max_speed)
            if voice / tempo > room:
                need = voice / tempo + GAP
        elif voice and tighten and room - voice > tighten:
            cut = room - voice - KEEP_PAUSE
            b = a + voice + KEEP_PAUSE
            need = b - a
        pieces.append({"a": a, "b": b, "id": str(s["id"]), "need": need, "tempo": tempo, "cut": cut})
    return pieces


def _runs(pieces):
    """Consecutive pieces that keep their speed (and nothing was cut between them) are encoded together
    (one ffmpeg call instead of dozens)."""
    runs = []
    for p in pieces:
        same = abs(p["need"] - (p["b"] - p["a"])) < 0.01
        if same and runs and runs[-1]["same"] and abs(p["a"] - runs[-1]["b"]) < 1e-6:
            runs[-1]["b"] = p["b"]
            runs[-1]["pieces"].append(p)
        else:
            runs.append({"a": p["a"], "b": p["b"], "need": p["need"], "same": same, "pieces": [p]})
    return runs


def decode_voice(path, tempo=1.0):
    args = [media._bin("ffmpeg"), "-v", "error", "-i", str(path)]
    if tempo > 1.001:
        args += ["-filter:a", f"atempo={tempo:.4f}"]  # keeps the pitch
    out = media.run(args + ["-f", "f32le", "-ac", "1", "-ar", str(SR), "-"]).stdout
    return trim_silence(np.frombuffer(out, dtype=np.float32))


def decode_music(path, seconds):
    """The music in stereo, repeated until it covers `seconds`, faded in (1 s) and out (3 s)."""
    out = media.run([media._bin("ffmpeg"), "-v", "error", "-i", str(path), "-vn", "-f", "f32le", "-ac", "2",
                     "-ar", str(SR), "-"]).stdout
    m = np.frombuffer(out, dtype=np.float32).reshape(-1, 2)
    n = int(seconds * SR)
    if not len(m) or float(np.max(np.abs(m))) < 1e-4:
        raise RuntimeError(f"A música {Path(path).name} está muda (ou não é um áudio).")
    m = np.tile(m, (n // len(m) + 1, 1))[:n].copy()
    fi, fo = min(n, SR), min(n, 3 * SR)
    m[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)[:, None]
    m[n - fo:] *= np.linspace(1, 0, fo, dtype=np.float32)[:, None]
    return m


def duck_curve(spans, seconds, duck_db=DUCK_DB, attack=0.02, release=0.4, lead=0.15):
    """Gain (linear, one value per sample) for the music: down `duck_db` while a voice plays (spans of seconds),
    starting a little before the voice and coming back slowly after it, as a sidechain gate would (ffmpeg-skill)."""
    frames = int(seconds / FRAME) + 1
    on = np.zeros(frames, dtype=bool)
    for a, b in spans:
        on[max(0, int((a - lead) / FRAME)):min(frames, int(b / FRAME) + 1)] = True
    low = 10 ** (-duck_db / 20)
    up, down = 1 - np.exp(-FRAME / release), 1 - np.exp(-FRAME / attack)
    g, cur = np.empty(frames, dtype=np.float32), 1.0
    for i in range(frames):
        target = low if on[i] else 1.0
        cur += (target - cur) * (down if target < cur else up)
        g[i] = cur
    n, step = int(seconds * SR), 1 << 20
    out, xs = np.empty(n, dtype=np.float32), np.arange(frames) * FRAME
    for i in range(0, n, step):   # in pieces: a long video would need gigabytes in one go
        out[i:i + step] = np.interp(np.arange(i, min(n, i + step)) / SR, xs, g)
    return out


def voice_seconds(path):
    return round(len(decode_voice(path)) / SR, 2)


def write_wav(pcm, path):
    import wave
    pcm = np.asarray(pcm)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1 if pcm.ndim == 1 else pcm.shape[1])
        w.setsampwidth(2)
        w.setframerate(SR)
        for i in range(0, len(pcm), 1 << 20):
            w.writeframes((np.clip(pcm[i:i + (1 << 20)], -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def _pmap(fn, items, workers=8):
    """fn over items in parallel threads, results in order. Starting ffmpeg costs most of a short call on Windows
    (about a second each with the antivirus looking), so the short calls are made side by side."""
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return list(pool.map(fn, items))


# ---------------------------------------------------------------- captions
# Styles after claude-shorts (Clean / Bold / Bounce) and ffmpeg-skill's ASS captions. Size is a share of the
# frame's short side; words per caption and the lit-up word follow claude-shorts.
STYLES = {
    "limpa": {"font": "Arial", "size": 0.055, "upper": False, "words": 7, "chars": 42, "outline": 0.035,
              "shadow": 0.045, "active": None},
    "destaque": {"font": "Arial", "size": 0.072, "upper": True, "words": 3, "chars": 22, "outline": 0.06,
                 "shadow": 0.0, "active": ["FFD700"]},
    "pop": {"font": "Impact", "size": 0.088, "upper": True, "words": 2, "chars": 16, "outline": 0.07, "shadow": 0.0,
            "active": ["00FFFF", "FF00FF", "00FF00", "FFFF00", "FF6600", "FF0066"], "pop": True},
}
SRT_STYLE = {"upper": False, "words": 14, "chars": 84}   # .srt for YouTube: up to two lines per caption


def _ass_color(rgb, alpha=0):
    return f"&H{alpha:02X}{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}"


def _ass_ts(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _srt_ts(t):
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def caption_pages(text, start, seconds, style, until=None):
    """The paragraph said from `start` for `seconds` -> captions [{a, b, words: [(word, a, b)]}].
    Each word gets time by its length (longer words take longer to say; a comma or a full stop adds a pause), and
    a caption ends at a sentence end or when it gets too long."""
    words = (text or "").replace("\n", " ").split()
    if not words or seconds <= 0:
        return []
    weight = [len(w) + 1 + (3 if w[-1] in ".!?…" else 2 if w[-1] in ",;:" else 0) for w in words]
    unit, t, timed = seconds / sum(weight), start, []
    for w, k in zip(words, weight):
        timed.append([w.upper() if style.get("upper") else w, t, t + k * unit])
        t += k * unit
    pages, cur = [], []
    for w in timed:
        if cur and (len(cur) >= style["words"] or len(" ".join(x[0] for x in cur + [w])) > style["chars"]):
            pages.append(cur)
            cur = []
        cur.append(w)
        if w[0][-1] in ".!?…":
            pages.append(cur)
            cur = []
    if cur:
        pages.append(cur)
    out = []
    for i, p in enumerate(pages):
        end = pages[i + 1][0][1] if i + 1 < len(pages) else p[-1][2] + 0.25
        if until is not None:
            end = min(end, until)
        out.append({"a": p[0][1], "b": max(end, p[0][1] + 0.1), "words": [tuple(w) for w in p]})
    return out


def _ass_text(s):
    return s.replace("\\", "/").replace("{", "(").replace("}", ")")


def captions_ass(events, style_name, width, height):
    """events: [(start, seconds, text)] in the new video -> the .ass file text (burned in by ffmpeg/libass)."""
    st = STYLES[style_name]
    base = min(width, height)
    size = round(base * st["size"])
    vertical = height > width
    margin_v = round(height * (0.18 if vertical else 0.07))   # above TikTok/Shorts buttons on vertical
    margin_lr = round(width * 0.06)
    back = _ass_color("000000", 0x60)
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\n"
            "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, Encoding\n"
            f"Style: D,{st['font']},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,{back},-1,0,0,0,100,100,0,0,1,"
            f"{max(1.0, size * st['outline']):.1f},{size * st['shadow']:.1f},2,{margin_lr},{margin_lr},{margin_v},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines, n = [], 0
    nxt = [e[0] for e in events[1:]] + [None]
    for (start, seconds, text), until in zip(events, nxt):
        for page in caption_pages(text, start, seconds, st, until):
            words = [_ass_text(w[0]) for w in page["words"]]
            if not st["active"]:
                lines.append(f"Dialogue: 0,{_ass_ts(page['a'])},{_ass_ts(page['b'])},D,,0,0,0,,{{\\fad(150,0)}}"
                             + " ".join(words))
                continue
            for i, (_, a, b) in enumerate(page["words"]):
                end = page["words"][i + 1][1] if i + 1 < len(words) else page["b"]
                color = _ass_color(st["active"][n % len(st["active"])])
                n += 1
                lit = [f"{{\\c{color}}}{w}{{\\c&H00FFFFFF}}" if k == i else w for k, w in enumerate(words)]
                anim = ("{\\fscx70\\fscy70\\t(0,100,\\fscx118\\fscy118)\\t(100,180,\\fscx100\\fscy100)}"
                        if st.get("pop") and i == 0 else "")
                lines.append(f"Dialogue: 0,{_ass_ts(a)},{_ass_ts(end)},D,,0,0,0,,{anim}" + " ".join(lit))
    return head + "\n".join(lines) + "\n"


def captions_srt(events):
    blocks, n = [], 0
    nxt = [e[0] for e in events[1:]] + [None]
    for (start, seconds, text), until in zip(events, nxt):
        for page in caption_pages(text, start, seconds, SRT_STYLE, until):
            n += 1
            blocks.append(f"{n}\n{_srt_ts(page['a'])} --> {_srt_ts(page['b'])}\n{' '.join(w[0] for w in page['words'])}\n")
    return "\n".join(blocks)


# ---------------------------------------------------------------- loudness and the final check
def measure(path):
    """Loudness of a file's audio (EBU R128, as loudnorm measures it) -> dict with input_i, input_tp, ..."""
    err = media.run([media._bin("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af",
                     f"loudnorm=I={LUFS}:TP={TRUE_PEAK}:LRA={LRA}:print_format=json", "-f", "null", "-"]).stderr
    text = err.decode("utf-8", "replace")
    found = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", text)
    if not found:
        return None
    return {k: float(v) for k, v in json.loads(found[-1]).items() if k != "normalization_type" and _num(v)}


def _num(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _loudnorm(m):
    if not m or m.get("input_i", -99) < -70:   # silence: nothing to measure, use the one-pass filter
        return f"loudnorm=I={LUFS}:TP={TRUE_PEAK}:LRA={LRA}"
    return (f"loudnorm=I={LUFS}:TP={TRUE_PEAK}:LRA={LRA}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m.get('target_offset', 0)}:"
            "linear=true")


def _stream_seconds(path):
    out = media.run([media._bin("ffprobe"), "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json",
                     str(path)]).stdout
    res = {}
    for s in json.loads(out).get("streams", []):
        if _num(s.get("duration")):
            res[s["codec_type"]] = float(s["duration"])
    return res


def check(path, vertical=False):
    """The self-check after the render (ghost-editor's idea): picture and sound of the same length, loudness at
    YouTube's level, no peak that distorts, and Shorts within their length."""
    checks = []
    lens = _stream_seconds(path)
    v, a = lens.get("video"), lens.get("audio")
    if v and a:
        checks.append({"ok": abs(v - a) < 0.3, "text": f"Imagem e som com a mesma duração ({v:.1f}s e {a:.1f}s)"})
    m = measure(path)
    if m:
        checks.append({"ok": abs(m["input_i"] - LUFS) <= 1.5,
                       "text": f"Volume no padrão do YouTube: {m['input_i']:.1f} LUFS (meta {LUFS:.0f})"})
        checks.append({"ok": m["input_tp"] <= TRUE_PEAK + 0.6,
                       "text": f"Sem estouro no som: pico {m['input_tp']:.1f} dB (máximo {TRUE_PEAK:.0f})"})
    if vertical and v:
        checks.append({"ok": v <= SHORTS_MAX, "text": f"Duração para Shorts: {v:.0f}s (o YouTube aceita até {SHORTS_MAX}s)"})
    return checks


# ---------------------------------------------------------------- the dubbed video
def _fonts_dir():
    d = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    return str(d).replace("\\", "/").replace(":", "\\\\:") if d.is_dir() else None


def compile_video(video, segments, voices, out_path, work, max_speed=MAX_SPEED, progress=lambda m, f=None: None,
                  texts=None, captions="", music=None, music_db=-14.0, tighten=0.0, vertical=False):
    """voices: {id: audio file}; texts: {id: what the voice says} (for the captions and the .srt).
    Writes the dubbed .mp4 to out_path and a .srt next to it.
    -> {"path", "srt", "slowed", "sped", "trimmed", "seconds", "checks"}."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob("*"):
        old.unlink()
    texts = texts or {}
    info = media.probe(video)
    fps = info["fps"] or 30.0
    progress("Medindo os áudios…", 0.02)
    keys = list(voices)
    pcm = dict(zip(keys, _pmap(lambda k: decode_voice(voices[k]), keys)))
    gains = {k: level_gain(v) for k, v in pcm.items()}
    pieces = plan(segments, info["duration"], {k: len(v) / SR for k, v in pcm.items()}, max_speed, tighten)
    runs = _runs(pieces)

    ffmpeg = media._bin("ffmpeg")

    def encode(n, r):
        src = r["b"] - r["a"]
        vf = []
        if not r["same"]:
            slow = min(r["need"] / src, MAX_SLOW)
            vf.append(f"setpts={slow:.5f}*PTS")
            hold = r["need"] - src * slow
            if hold > 0.01:
                vf.append(f"tpad=stop_mode=clone:stop_duration={hold:.3f}")
        vf.append(f"fps={fps:.5f}")
        out = work / f"p{n:04d}.mp4"
        media.run([ffmpeg, "-y", "-v", "error", "-ss", f"{r['a']:.3f}", "-t", f"{src:.3f}", "-i", str(video), "-an",
                   "-vf", ",".join(vf), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                   "-video_track_timescale", "90000", str(out)])
        return out

    # a few pieces at a time: each ffmpeg call is short and alone doesn't use the whole processor
    files, finished = [None] * len(runs), 0
    with ThreadPoolExecutor(max_workers=max(1, min(4, (os.cpu_count() or 2) // 2))) as pool:
        futures = {pool.submit(encode, n, r): n for n, r in enumerate(runs)}
        for fut in as_completed(futures):
            files[futures[fut]] = fut.result()
            finished += 1
            progress(f"Cortando e montando o vídeo… {finished}/{len(runs)}", 0.05 + 0.65 * finished / len(runs))
    (work / "lista.txt").write_text("".join(f"file '{f.name}'\n" for f in files), encoding="utf-8")
    joined = work / "video.mp4"
    media.run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(work / "lista.txt"),
               "-c", "copy", str(joined)])

    # each voice goes where its piece really starts in the new video (measured, not computed)
    progress("Colocando as vozes…", 0.74)
    t, starts = 0.0, {}
    for r, real in zip(runs, _pmap(lambda f: media.duration(str(f)), files)):
        for p in r["pieces"]:
            starts[id(p)] = t + (p["a"] - r["a"] if r["same"] else 0.0)
        t += real
    n = int(t * SR)
    track = np.zeros(n + SR, dtype=np.float32)
    voiced = [p for p in pieces if p["id"] and p["id"] in voices]
    fast = [p for p in voiced if p["tempo"] > 1.001]
    faster = {id(p): v for p, v in zip(fast, _pmap(lambda p: decode_voice(voices[p["id"]], p["tempo"]), fast))}
    sped, slowed, events = len(fast), 0, []
    for p in voiced:
        v = faster.get(id(p), pcm[p["id"]]) * gains[p["id"]]
        slowed += p["need"] > p["b"] - p["a"] + 0.01
        i = int(starts[id(p)] * SR)
        end = min(len(track), i + len(v))
        track[i:end] += v[:end - i]
        events.append((starts[id(p)], len(v) / SR, texts.get(p["id"], "")))
    track = track[:n]
    events.sort(key=lambda e: e[0])

    if music:
        progress("Colocando a música de fundo…", 0.8)
        mix = decode_music(music, t)
        mix *= (duck_curve([(a, a + s) for a, s, _ in events], t) * np.float32(10 ** (music_db / 20)))[:, None]
        mix += track[:, None]
    else:
        mix = np.repeat(track[:, None], 2, axis=1)
    write_wav(mix, work / "som.wav")
    loud = measure(work / "som.wav")   # first pass of the two-pass loudnorm (ffmpeg-skill)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    srt = out_path.with_suffix(".srt")
    srt.write_text(captions_srt([e for e in events if e[2].strip()]), encoding="utf-8-sig")

    progress("Juntando vídeo, som e legenda…" if captions or vertical else "Juntando vídeo e som…", 0.86)
    w, h = info.get("width") or 1920, info.get("height") or 1080
    chain, src = [], "[0:v]"
    if vertical and w > h:
        vw, vh = VERTICAL
        # the video whole in the middle, and the same video blurred and zoomed behind it (ffmpeg-skill "pad blur")
        chain.append(f"[0:v]split[m][b];[b]scale={vw // 4}:{vh // 4}:force_original_aspect_ratio=increase,"
                     f"crop={vw // 4}:{vh // 4},boxblur=12:2,scale={vw}:{vh}[bg];[m]scale={vw}:-2[fg];"
                     f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[fit]")
        src, w, h = "[fit]", vw, vh
    if captions in STYLES and events:
        (work / "legenda.ass").write_text(captions_ass([e for e in events if e[2].strip()], captions, w, h),
                                          encoding="utf-8")
        fonts = _fonts_dir()
        chain.append(f"{src}ass=legenda.ass{':fontsdir=' + fonts if fonts else ''}[v]")
        src = "[v]"
    args = [ffmpeg, "-y", "-v", "error", "-i", str(joined), "-i", "som.wav"]
    if chain:
        args += ["-filter_complex", ";".join(chain), "-map", src, "-map", "1:a", "-c:v", "libx264", "-preset",
                 "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    else:
        args += ["-map", "0:v", "-map", "1:a", "-c:v", "copy"]
    media.run(args + ["-af", _loudnorm(loud), "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k",
                      "-movflags", "+faststart", "-shortest", str(out_path.resolve())], cwd=str(work))

    progress("Conferindo o resultado…", 0.95)
    checks = check(out_path, vertical)
    for f in work.glob("*"):
        f.unlink()
    trimmed = sum(p["cut"] for p in pieces)
    return {"path": str(out_path), "srt": str(srt), "sped": int(sped), "slowed": int(slowed),
            "trimmed": round(trimmed, 1), "seconds": round(t, 1), "checks": checks}


def natural_key(name):
    """'fala 10.mp3' after 'fala 9.mp3' (and ElevenLabs' date-time names in the order they were made)."""
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", Path(name).name)]
