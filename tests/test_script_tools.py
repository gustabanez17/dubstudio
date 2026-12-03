import docx
import pytest

from app import script_tools as st
from app.languages import default_cps


def test_parse_glossary():
    fixes, notes = st.parse_glossary(
        "Minicraft => Minecraft\n\n  Clube Brookies => Clube Brookhaven \nRobux = moeda do Roblox\n => vazio")
    assert fixes == [("Minicraft", "Minecraft"), ("Clube Brookies", "Clube Brookhaven")]
    assert notes == ["Robux = moeda do Roblox"]


def test_apply_glossary_whole_word_case_insensitive():
    segs = [{"id": 1, "text": "Jogando minicraft com os Minicrafters"}, {"id": 2, "text": "MINICRAFT!"}]
    out, n = st.apply_glossary(segs, "Minicraft => Minecraft")
    assert [s["text"] for s in out] == ["Jogando Minecraft com os Minicrafters", "Minecraft!"]
    assert n == 2
    assert segs[0]["text"] == "Jogando minicraft com os Minicrafters"  # input untouched


def test_slots_timed_uses_pause_until_next_phrase():
    segs = [{"id": 1, "text": "a", "start": 0.0, "end": 2.0}, {"id": 2, "text": "b", "start": 3.0, "end": 4.0}]
    s = st.slots(segs)
    assert s[1] == {"ideal": 2.0, "max": 2.9}
    assert s[2] == {"ideal": 1.0, "max": 2.4}  # last one: 1.5 s after it ends


def test_slots_without_video_are_estimated():
    s = st.slots([{"id": 7, "text": "x" * 28, "start": None, "end": None}])
    assert s[7]["estimated"] is True
    assert s[7]["ideal"] == 2.0


SLOT = {"ideal": 2.0, "max": 2.5}


@pytest.mark.parametrize("chars,status", [
    (0, "vazio"),
    (30, "verde"),       # 2.0 s at 15 cps
    (34, "amarelo"),     # 2.27 s: goes into the pause
    (40, "vermelho"),    # 2.67 s: longer than the max
    (16, "verde"),       # 1.07 s: short is fine, never padded
    (14, "amarelo"),     # 0.93 s: under half the time, something may be missing
])
def test_fit(chars, status):
    assert st.fit("x" * chars, SLOT, 15.0, "en")["status"] == status


def test_fit_counts_numbers_as_spoken():
    assert st.fit("x" * 20, SLOT, 15.0, "en")["status"] == "verde"
    assert st.fit("x" * 20 + " 2026", SLOT, 15.0, "en")["status"] == "amarelo"  # +17 spoken characters


def test_cps_for_prefers_creator_calibration():
    assert st.cps_for({"cps": {"en": 17.5}}, "en") == 17.5
    assert st.cps_for({"cps": {}}, "es") == default_cps("es")
    assert st.cps_for(None, "ja") == default_cps("ja")


@pytest.mark.parametrize("t,expected", [
    (0, "00:00:00,000"),
    (1.5, "00:00:01,500"),
    (3661.25, "01:01:01,250"),
    (59.9996, "00:01:00,000"),
    (None, "00:00:00,000"),
])
def test_srt_timestamp(t, expected):
    assert st._srt_ts(t) == expected


SEGS = [{"id": 1, "text": "Olá", "start": 0.0, "end": 1.2}, {"id": 2, "text": "Tchau", "start": 2.0, "end": 3.5},
        {"id": 3, "text": "Fim", "start": 4.0, "end": 5.0}]


def test_export_srt_translation_skips_empty(tmp_path):
    p = st.export_srt(SEGS, {"1": "Hello", "2": "  ", "3": "The end"}, tmp_path / "en.srt")
    raw = open(p, "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM: Premiere reads accents correctly
    assert raw.decode("utf-8-sig").replace("\r\n", "\n") == "1\n00:00:00,000 --> 00:00:01,200\nHello\n\n2\n00:00:04,000 --> 00:00:05,000\nThe end\n"


def test_export_srt_portuguese(tmp_path):
    p = st.export_srt(SEGS, None, tmp_path / "pt.srt")
    assert "Tchau" in open(p, encoding="utf-8-sig").read()


def test_export_txt(tmp_path):
    p = st.export_txt(SEGS, {"1": "Hello"}, tmp_path / "en.txt", "Vídeo", "Inglês")
    lines = open(p, encoding="utf-8").read().splitlines()
    assert lines[0] == "Vídeo — Inglês"
    assert lines[2] == "[1] 00:00.0  Hello"


def test_export_docx_table(tmp_path):
    p = st.export_docx(SEGS, {"1": "Hello", "2": "Bye"}, str(tmp_path / "en.docx"), "Vídeo", "Inglês")
    table = docx.Document(p).tables[0]
    assert [c.text for c in table.rows[0].cells] == ["Tempo", "Português", "Inglês"]
    assert [c.text for c in table.rows[2].cells] == ["#2  00:02.0", "Tchau", "Bye"]
    assert len(table.rows) == 4
