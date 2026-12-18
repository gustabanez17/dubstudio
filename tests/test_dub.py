"""Edição: ElevenLabs voices attached per paragraph and the dubbed video compiled without the original sound."""
import shutil

import numpy as np
import pytest

from app import db, dub, media
from app.api import Api

SR = dub.SR
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg não instalado")


def tone(seconds, freq=440.0, pad=0.0):
    t = np.arange(int(seconds * SR)) / SR
    s = (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    z = np.zeros(int(pad * SR), dtype=np.float32)
    return np.concatenate([z, s, z])


def test_silence_at_the_ends_is_cut():
    pcm = tone(1.0, pad=0.5)
    out = dub.trim_silence(pcm)
    assert 1.0 <= len(out) / SR <= 1.1
    assert len(dub.trim_silence(np.zeros(SR, dtype=np.float32))) == 0


def test_one_audio_is_cut_at_the_longest_pauses():
    z = lambda s: np.zeros(int(s * SR), dtype=np.float32)  # noqa: E731
    pcm = np.concatenate([tone(1.0), z(0.3), tone(0.5), z(1.0), tone(2.0), z(0.9), tone(0.7)])
    parts = dub.split_by_pauses(pcm, 3)  # the 0.3 s pause is inside a paragraph: not cut there
    assert [round(len(p) / SR, 1) for p in parts] == [1.8, 2.1, 0.7]
    with pytest.raises(ValueError, match="trecho"):
        dub.split_by_pauses(pcm, 6)


def test_plan_speeds_up_a_little_then_stretches_the_video():
    segs = [{"id": 1, "start": 1.0}, {"id": 2, "start": 3.0}, {"id": 3, "start": 5.0}]
    p = dub.plan(segs, 8.0, {"1": 1.5, "2": 2.2, "3": 4.0}, max_speed=0.15)
    assert p[0] == {"a": 0.0, "b": 1.0, "id": None, "need": 1.0, "tempo": 1.0}  # before the first line: untouched
    assert p[1]["tempo"] == 1.0 and p[1]["need"] == 2.0                       # fits
    assert p[2]["tempo"] == pytest.approx(1.1) and p[2]["need"] == 2.0          # 10% faster is enough
    assert p[3]["tempo"] == pytest.approx(1.15)                                  # the rest: longer video
    assert p[3]["need"] == pytest.approx(4.0 / 1.15 + dub.GAP)
    assert [r["same"] for r in dub._runs(p)] == [True, False]  # 3 pieces at normal speed are encoded at once


def test_names_in_the_order_she_made_them():
    names = ["fala 10.mp3", "fala 9.mp3", "fala 1.mp3"]
    assert sorted(names, key=dub.natural_key) == ["fala 1.mp3", "fala 9.mp3", "fala 10.mp3"]


# ---------------------------------------------------------------- with ffmpeg
@pytest.fixture
def video(tmp_path):
    out = tmp_path / "original.mp4"
    media.run([media._bin("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=6",
               "-f", "lavfi", "-i", "sine=frequency=3000:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-shortest", str(out)])
    return out


def band(pcm, a, b, freq):
    """How strong `freq` is between a and b seconds."""
    x = pcm[int(a * 48000):int(b * 48000)]
    spec = np.abs(np.fft.rfft(x))
    f = np.fft.rfftfreq(len(x), 1 / 48000)
    return spec[(f > freq - 30) & (f < freq + 30)].max() / (spec.max() + 1e-9)


@needs_ffmpeg
def test_compiled_video_has_only_the_voices_and_a_longer_piece(tmp_path, video):
    v1 = dub.write_wav(tone(1.2, 440, pad=0.3), tmp_path / "v1.wav")
    v2 = dub.write_wav(tone(3.0, 660, pad=0.2), tmp_path / "v2.wav")
    segs = [{"id": 1, "start": 0.5, "end": 2.0}, {"id": 2, "start": 2.5, "end": 4.0}, {"id": 3, "start": 4.5, "end": 5.5}]
    res = dub.compile_video(str(video), segs, {"1": v1, "2": v2}, tmp_path / "out" / "dublado.mp4", tmp_path / "work")
    assert res["sped"] == 1 and res["slowed"] == 1
    total = 6 + (3.0 / 1.15 + dub.GAP - 2.0)
    assert media.duration(res["path"]) == pytest.approx(total, abs=0.15)
    pcm = np.frombuffer(media.run([media._bin("ffmpeg"), "-v", "error", "-i", res["path"], "-f", "f32le", "-ac", "1",
                                   "-ar", "48000", "-"]).stdout, dtype=np.float32)
    assert band(pcm, 0.6, 1.6, 440) > 0.5                    # voice 1 where paragraph 1 starts
    assert band(pcm, 2.7, 4.5, 660 * 1.0) > 0.3              # voice 2 (sped up keeps the pitch)
    assert np.abs(pcm[int((total - 1.0) * 48000):int((total - 0.6) * 48000)]).max() < 0.01  # no original sound
    assert band(pcm, 0.0, total - 0.2, 3000) < 0.05


@needs_ffmpeg
def test_api_attaches_splits_and_compiles(profile, tmp_path, video):
    api = Api()
    api._push = lambda *a: None
    jid = db.create_job(None, "Teste", str(video), "")
    segs = [{"id": 1, "start": 0.5, "end": 2.0, "text": "um"}, {"id": 2, "start": 2.5, "end": 4.0, "text": "dois"},
            {"id": 3, "start": 4.5, "end": 5.5, "text": "três"}]
    db.update_job(jid, segments=segs, translations={"en": {"1": "one", "2": "two", "3": "three"}})
    a = dub.write_wav(tone(1.0, pad=0.2), tmp_path / "fala 2.wav")
    b = dub.write_wav(tone(0.8, pad=0.2), tmp_path / "fala 10.wav")
    assert api.attach_voices(jid, "en", [str(b), str(a)]) == {"assigned": 2, "left": 0}
    dubs = db.get_job(jid)["dubs"]["en"]
    assert dubs["1"]["name"] == "fala 2.wav" and dubs["2"]["name"] == "fala 10.wav" and dubs["1"]["text"] == "one"
    assert dubs["1"]["seconds"] == pytest.approx(1.0, abs=0.1)
    assert api.voice_audio(jid, "en", 1).startswith("data:audio/wav;base64,")

    api.remove_voice(jid, "en", 2)
    z = np.zeros(int(0.8 * SR), dtype=np.float32)
    both = dub.write_wav(np.concatenate([tone(1.0), z, tone(0.6)]), tmp_path / "tudo.wav")
    assert api.split_voice(jid, "en", str(both)) == {"assigned": 2, "left": 0}
    dubs = db.get_job(jid)["dubs"]["en"]
    assert set(dubs) == {"1", "2", "3"} and dubs["3"]["seconds"] == pytest.approx(0.6, abs=0.1)

    api.save_script(jid, ["um", "dois"])  # paragraph 3 removed: its voice goes too
    assert set(db.get_job(jid)["dubs"]["en"]) == {"1", "2"}

    done = {}
    api._push = lambda task, kind, payload: done.update({kind: payload})
    import time
    api.compile_dub(jid, "en")
    for _ in range(300):
        if "done" in done or "error" in done:
            break
        time.sleep(0.1)
    assert "done" in done, done
    assert done["done"]["path"].endswith("_en_dublado.mp4") and media.duration(done["done"]["path"]) > 5
