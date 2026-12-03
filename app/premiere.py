"""Export an FCP7 XML sequence that Premiere Pro imports (File > Import).

V1 = original video, A1 = original audio, and one range marker per phrase covering exactly the
time the creator spoke. Each marker carries the translation, the Portuguese line and the character
budget, so she can drop the ElevenLabs audio onto the marker and see at once if it fits.
"""
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from . import media


def _url(p):
    return "file://localhost/" + quote(str(Path(p).resolve()).replace("\\", "/"))


def export(job, lang, lang_name, texts, fits, out_path):
    info = media.probe(job["video_path"])
    fps = info["fps"] or 30.0
    ntsc = abs(fps - round(fps)) > 0.01
    tb = round(fps)
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{'TRUE' if ntsc else 'FALSE'}</ntsc></rate>"
    total = int(info["duration"] * tb)
    fr = lambda sec: int(round(sec * tb))  # noqa: E731
    vname = escape(Path(job["video_path"]).name)
    w, h = info["width"] or 1920, info["height"] or 1080

    tags = {"verde": "", "amarelo": "[AJUSTAR] ", "vermelho": "[LONGA] ", "vazio": "[SEM TRADUÇÃO] "}
    markers = []
    for s in job["segments"]:
        t = texts.get(str(s["id"]), "")
        f = fits.get(s["id"], {"status": "vazio", "label": ""})
        comment = f"{lang_name}: {t or '-'} | PT: {s['text']} | {f['label']}"
        markers.append(f"<marker><name>{escape(tags.get(f['status'], '') + '#' + str(s['id']) + ' ' + (t or s['text'])[:50])}</name>"
                       f"<comment>{escape(comment)}</comment><in>{fr(s['start'])}</in><out>{fr(s['end'])}</out></marker>")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE xmeml>
<xmeml version="4"><sequence id="seq-1"><name>{escape(job['title'])} - {escape(lang_name)}</name><duration>{total}</duration>{rate}
<media>
<video><format><samplecharacteristics>{rate}<width>{w}</width><height>{h}</height></samplecharacteristics></format>
<track><clipitem id="v-1"><name>{vname}</name><duration>{total}</duration>{rate}<start>0</start><end>{total}</end><in>0</in><out>{total}</out>
<file id="file-video"><name>{vname}</name><pathurl>{_url(job['video_path'])}</pathurl>{rate}<duration>{total}</duration>
<media><video><samplecharacteristics><width>{w}</width><height>{h}</height></samplecharacteristics></video><audio><channelcount>2</channelcount></audio></media></file>
</clipitem></track></video>
<audio>
<track><clipitem id="a-1"><name>{vname} (original)</name><duration>{total}</duration>{rate}<start>0</start><end>{total}</end><in>0</in><out>{total}</out>
<file id="file-video"/><sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack></clipitem></track>
<track></track>
</audio>
</media>
{''.join(markers)}
</sequence></xmeml>"""
    Path(out_path).write_text(xml, encoding="utf-8")
    return out_path
