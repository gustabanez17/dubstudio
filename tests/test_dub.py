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
    assert p[0] == {"a": 0.0, "b": 1.0, "id": None, "need": 1.0, "tempo": 1.0, "cut": 0.0}  # before the first line
    assert p[1]["tempo"] == 1.0 and p[1]["need"] == 2.0                       # fits
    assert p[2]["tempo"] == pytest.approx(1.1) and p[2]["need"] == 2.0          # 10% faster is enough
    assert p[3]["tempo"] == pytest.approx(1.15)                                  # the rest: longer video
    assert p[3]["need"] == pytest.approx(4.0 / 1.15 + dub.GAP)
    assert [r["same"] for r in dub._runs(p)] == [True, False]  # 3 pieces at normal speed are encoded at once


def test_long_pauses_after_the_voice_are_cut_when_asked():
    segs = [{"id": 1, "start": 0.0}, {"id": 2, "start": 5.0}, {"id": 3, "start": 6.0}]
    keep = dub.plan(segs, 9.0, {"1": 1.0, "2": 0.8, "3": 1.0})
    assert keep[0]["b"] == 5.0 and keep[0]["cut"] == 0.0
    p = dub.plan(segs, 9.0, {"1": 1.0, "2": 0.8, "3": 1.0}, tighten=1.5)
    assert p[0]["b"] == pytest.approx(1.0 + dub.KEEP_PAUSE) and p[0]["cut"] == pytest.approx(4.0 - dub.KEEP_PAUSE)
    assert p[1]["b"] == 6.0 and p[1]["cut"] == 0.0        # 0.2 s of pause: kept
    assert p[2]["b"] == pytest.approx(1.0 + 6.0 + dub.KEEP_PAUSE)
    # a cut piece is not joined with the next one (the video jumps there); 2 and 3 still touch
    assert len(dub._runs(p)) == 2 and len(dub._runs(keep)) == 1


def test_every_voice_is_brought_to_the_same_level():
    soft, loud = tone(1.0) * 0.2, tone(1.0)
    rms = lambda x: 20 * np.log10(np.sqrt(np.mean(x ** 2)))  # noqa: E731
    assert rms(soft * dub.level_gain(soft)) == pytest.approx(dub.VOICE_DB, abs=0.5)
    assert rms(loud * dub.level_gain(loud)) == pytest.approx(dub.VOICE_DB, abs=0.5)
    whisper = tone(1.0) * 0.06                                   # never more than 12 dB up
    assert dub.level_gain(whisper) == pytest.approx(10 ** (12 / 20), rel=0.01)


def test_music_goes_down_while_someone_talks():
    g = dub.duck_curve([(2.0, 4.0)], 8.0)
    at = lambda t: g[int(t * SR)]  # noqa: E731
    assert at(0.5) == pytest.approx(1.0, abs=0.01)
    assert at(3.0) == pytest.approx(10 ** (-dub.DUCK_DB / 20), abs=0.01)
    assert at(1.95) < 0.6                     # starts going down a little before the voice
    assert 0.3 < at(4.3) < 0.95 and at(7.5) > 0.98   # comes back slowly after it


def test_captions_follow_the_voice_word_by_word():
    pages = dub.caption_pages("Hi guys, welcome back to the channel. Let's go!", 10.0, 4.0, dub.STYLES["destaque"])
    words = [w for p in pages for w in p["words"]]
    assert words[0][0] == "HI" and words[0][1] == 10.0 and words[-1][2] == pytest.approx(14.0)
    assert all(len(p["words"]) <= 3 for p in pages)
    assert [w[0] for w in pages[2]["words"]] == ["CHANNEL."]   # a sentence end closes the caption
    ass = dub.captions_ass([(10.0, 4.0, "Hi {guys}")], "destaque", 1920, 1080)
    assert "PlayResX: 1920" in ass and "{\\c&H0000D7FF}HI{\\c&H00FFFFFF} (GUYS)" in ass
    assert ass.count("Dialogue:") == 2                     # one per word, the word said lit up
    srt = dub.captions_srt([(1.5, 2.0, "Hello there."), (62.0, 1.0, "Bye")])
    assert srt.startswith("1\n00:00:01,500 --> ") and "2\n00:01:02,000 --> 00:01:03,250\nBye" in srt


def test_second_loudness_pass_uses_what_was_measured():
    m = {"input_i": -23.1, "input_tp": -4.0, "input_lra": 6.0, "input_thresh": -33.5, "target_offset": 0.3}
    f = dub._loudnorm(m)
    assert "measured_I=-23.1" in f and "linear=true" in f and "I=-14.0" in f
    assert "measured" not in dub._loudnorm(None) and "measured" not in dub._loudnorm({"input_i": -99.0})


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


@needs_ffmpeg
def test_finish_captions_music_cut_pauses_and_vertical(tmp_path, video):
    v1 = dub.write_wav(tone(1.0, 440, pad=0.2), tmp_path / "v1.wav")
    v2 = dub.write_wav(tone(0.8, 660, pad=0.2), tmp_path / "v2.wav")
    music = dub.write_wav(np.tile(tone(0.5, 220), 2), tmp_path / "musica.wav")
    segs = [{"id": 1, "start": 0.5, "end": 1.5}, {"id": 2, "start": 4.0, "end": 5.0}]
    res = dub.compile_video(str(video), segs, {"1": v1, "2": v2}, tmp_path / "out" / "d.mp4", tmp_path / "work",
                            texts={"1": "Hello guys.", "2": "Bye!"}, captions="pop", music=music, music_db=-14,
                            tighten=1.0, vertical=True)
    info = media.probe(res["path"])
    assert (info["width"], info["height"]) == dub.VERTICAL
    # both long pauses went: 3.5 s after the 1 s voice and 2 s after the 0.8 s one (voices keep 40 ms at each end)
    assert res["trimmed"] == pytest.approx((3.5 - 1.08 - dub.KEEP_PAUSE) + (2.0 - 0.88 - dub.KEEP_PAUSE), abs=0.1)
    assert media.duration(res["path"]) == pytest.approx(6.0 - res["trimmed"], abs=0.15)
    srt = (tmp_path / "out" / "d.srt").read_text(encoding="utf-8-sig")
    assert "Hello guys." in srt and "Bye!" in srt
    assert {c["ok"] for c in res["checks"]} == {True}, res["checks"]
    pcm = np.frombuffer(media.run([media._bin("ffmpeg"), "-v", "error", "-i", res["path"], "-f", "f32le", "-ac", "1",
                                   "-ar", "48000", "-"]).stdout, dtype=np.float32)
    assert band(pcm, 0.6, 1.4, 440) > 0.5                 # the voice on top
    assert band(pcm, 0.6, 1.4, 220) > 0.02                # the music under it, quieter
    assert band(pcm, 0.6, 1.4, 220) < band(pcm, 0.0, 0.3, 220)
