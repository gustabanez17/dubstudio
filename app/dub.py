"""Dubbed video: the voices she made in ElevenLabs (one audio per paragraph) put over the video, without the original sound.

How it is put together (ideas taken from open-source dubbing tools: pyvideotrans, ThioJoe's Auto-Synced-Translated-Dubs
and VideoLingo):
  1. Each audio has the silence at its start and end cut (ElevenLabs adds some), so the voice starts with the speech.
  2. The video is cut at the start of every paragraph: a piece runs from where the creator starts talking to where
     the next paragraph starts (the pause after the speech belongs to it).
  3. A voice that fits its piece just plays there. A longer one (the translation is complete, so it can run over)
     is first sped up a little (at most `max_speed`, 15% by default: more than that sounds rushed); whatever still
     doesn't fit makes the video of that piece last longer: slowed down up to half speed, then the last frame held.
  4. The pieces are encoded, joined and measured again (setpts is not exact to the millisecond, and errors add up
     over a long video), and each voice is placed where its piece really starts in the new video.
  5. The video keeps no original audio (no Portuguese anywhere): only the voices, with the loudness evened out.
"""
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


def plan(segments, duration, voices, max_speed=MAX_SPEED):
    """segments: [{id, start}] in order; voices: {id: seconds of voice (silence already cut)}.
    -> pieces of the original video [{a, b, id, need, tempo}]: piece [a, b) must last `need` seconds in the new
    video and its voice is played `tempo` times faster (1 = as it is)."""
    timed = [s for s in segments if s.get("start") is not None]
    pieces = []
    if timed and timed[0]["start"] > 0.05:
        pieces.append({"a": 0.0, "b": timed[0]["start"], "id": None, "need": timed[0]["start"], "tempo": 1.0})
    for i, s in enumerate(timed):
        a = s["start"]
        b = timed[i + 1]["start"] if i + 1 < len(timed) else duration
        b = max(b, a + 0.05)
        room, voice = b - a, voices.get(str(s["id"]))
        tempo, need = 1.0, room
        if voice and voice > room:
            tempo = min(voice / room, 1 + max_speed)
            if voice / tempo > room:
                need = voice / tempo + GAP
        pieces.append({"a": a, "b": b, "id": str(s["id"]), "need": need, "tempo": tempo})
    return pieces


def _runs(pieces):
    """Consecutive pieces that keep their speed are encoded together (one ffmpeg call instead of dozens)."""
    runs = []
    for p in pieces:
        same = abs(p["need"] - (p["b"] - p["a"])) < 0.01
        if same and runs and runs[-1]["same"]:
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


def voice_seconds(path):
    return round(len(decode_voice(path)) / SR, 2)


def write_wav(pcm, path):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(pcm, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def _pmap(fn, items, workers=8):
    """fn over items in parallel threads, results in order. Starting ffmpeg costs most of a short call on Windows
    (about a second each with the antivirus looking), so the short calls are made side by side."""
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return list(pool.map(fn, items))


def compile_video(video, segments, voices, out_path, work, max_speed=MAX_SPEED, progress=lambda m, f=None: None):
    """voices: {id: audio file}. Writes the dubbed .mp4 to out_path. -> {"path", "slowed", "sped", "seconds"}."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob("*"):
        old.unlink()
    info = media.probe(video)
    fps = info["fps"] or 30.0
    progress("Medindo os áudios…", 0.02)
    keys = list(voices)
    pcm = dict(zip(keys, _pmap(lambda k: decode_voice(voices[k]), keys)))
    pieces = plan(segments, info["duration"], {k: len(v) / SR for k, v in pcm.items()}, max_speed)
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
            progress(f"Cortando e montando o vídeo… {finished}/{len(runs)}", 0.05 + 0.75 * finished / len(runs))
    (work / "lista.txt").write_text("".join(f"file '{f.name}'\n" for f in files), encoding="utf-8")
    joined = work / "video.mp4"
    media.run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(work / "lista.txt"),
               "-c", "copy", str(joined)])

    # each voice goes where its piece really starts in the new video (measured, not computed)
    progress("Colocando as vozes…", 0.85)
    t, starts = 0.0, {}
    for r, real in zip(runs, _pmap(lambda f: media.duration(str(f)), files)):
        for p in r["pieces"]:
            starts[id(p)] = t + (p["a"] - r["a"] if r["same"] else 0.0)
        t += real
    track = np.zeros(int(t * SR) + SR, dtype=np.float32)
    voiced = [p for p in pieces if p["id"] and p["id"] in voices]
    fast = [p for p in voiced if p["tempo"] > 1.001]
    faster = {id(p): v for p, v in zip(fast, _pmap(lambda p: decode_voice(voices[p["id"]], p["tempo"]), fast))}
    sped, slowed = len(fast), 0
    for p in voiced:
        v = faster.get(id(p), pcm[p["id"]])
        slowed += p["need"] > p["b"] - p["a"] + 0.01
        i = int(starts[id(p)] * SR)
        end = min(len(track), i + len(v))
        track[i:end] += v[:end - i]
    write_wav(track[:int(t * SR)], work / "vozes.wav")

    progress("Juntando vídeo e vozes…", 0.92)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    media.run([ffmpeg, "-y", "-v", "error", "-i", str(joined), "-i", str(work / "vozes.wav"), "-map", "0:v", "-map", "1:a",
               "-c:v", "copy", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2", "-c:a", "aac",
               "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out_path)])
    for f in work.glob("*"):
        f.unlink()
    return {"path": str(out_path), "sped": int(sped), "slowed": int(slowed), "seconds": round(t, 1)}


def natural_key(name):
    """'fala 10.mp3' after 'fala 9.mp3' (and ElevenLabs' date-time names in the order they were made)."""
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", Path(name).name)]
