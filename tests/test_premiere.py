import xml.etree.ElementTree as ET

from app import media, premiere


def export(tmp_path, monkeypatch, fps=29.97):
    monkeypatch.setattr(media, "probe", lambda p: {"duration": 10.0, "fps": fps, "width": 1280, "height": 720})
    job = {"title": "Vídeo & <teste>", "video_path": str(tmp_path / "vídeo 1.mp4"), "segments": [
        {"id": 1, "text": "Olá", "start": 0.5, "end": 1.0},
        {"id": 2, "text": "Tchau", "start": 2.0, "end": 3.0},
    ]}
    fits = {1: {"status": "verde", "label": "ok"}, 2: {"status": "vermelho", "label": "longa"}}
    out = premiere.export(job, "en", "Inglês", {"1": "Hi & bye"}, fits, tmp_path / "seq.xml")
    return ET.parse(out).getroot()


def test_xml_is_valid_and_escaped(tmp_path, monkeypatch):
    root = export(tmp_path, monkeypatch)
    assert root.tag == "xmeml"
    assert root.find("sequence/name").text == "Vídeo & <teste> - Inglês"


def test_one_marker_per_phrase_in_frames(tmp_path, monkeypatch):
    markers = export(tmp_path, monkeypatch).findall("sequence/marker")
    assert [(m.find("in").text, m.find("out").text) for m in markers] == [("15", "30"), ("60", "90")]
    assert markers[0].find("name").text == "#1 Hi & bye"
    assert markers[1].find("name").text == "[LONGA] #2 Tchau"
    assert "PT: Olá" in markers[0].find("comment").text


def test_ntsc_flag(tmp_path, monkeypatch):
    assert export(tmp_path, monkeypatch, 29.97).find("sequence/rate/ntsc").text == "TRUE"
    assert export(tmp_path, monkeypatch, 30.0).find("sequence/rate/ntsc").text == "FALSE"


def test_video_path_is_a_file_url(tmp_path, monkeypatch):
    url = export(tmp_path, monkeypatch).find(".//pathurl").text
    assert url.startswith("file://localhost/")
    assert " " not in url and url.endswith("v%C3%ADdeo%201.mp4")
