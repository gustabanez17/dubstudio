"""Speech-to-text with timestamps (faster-whisper, local GPU when available)."""
import os
import site
import sys
from pathlib import Path

from .config import load_settings
from . import media


def _add_cuda_dlls():
    # pip wheels nvidia-cublas-cu12 / nvidia-cudnn-cu12 ship DLLs that Windows won't find on its own.
    roots = [Path(p) for p in site.getsitepackages()] + [Path(getattr(sys, "_MEIPASS", "."))]
    for root in roots:
        for sub in ("nvidia/cublas/bin", "nvidia/cudnn/bin", "nvidia/cuda_runtime/bin"):
            d = root / sub
            if d.is_dir():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]


_model = None
_model_key = None


def _load_model(progress):
    global _model, _model_key
    from faster_whisper import WhisperModel

    s = load_settings()
    name, device = s["whisper_model"], s["whisper_device"]
    key = (name, device)
    if _model is not None and _model_key == key:
        return _model
    _add_cuda_dlls()
    attempts = [("cuda", "float16"), ("cuda", "int8_float16"), ("cpu", "int8")]
    if device == "cpu":
        attempts = [("cpu", "int8")]
    elif device == "cuda":
        attempts = attempts[:2]
    last = None
    for dev, ctype in attempts:
        try:
            progress(f"Carregando Whisper {name} ({dev}, {ctype})… na 1ª vez baixa o modelo (~3 GB)")
            _model = WhisperModel(name, device=dev, compute_type=ctype)
            _model_key = key
            return _model
        except Exception as e:  # noqa: BLE001 - try next backend
            last = e
    raise RuntimeError(f"Não foi possível carregar o Whisper: {last}")


def transcribe(video_path: str, work_dir: Path, progress=lambda m, frac=None: None):
    """Return (paragraphs [{id, start, end, text}], words [(start, end, word)]) in Portuguese.
    progress(message, fraction 0..1 or None)."""
    wav = str(work_dir / "audio_16k.wav")
    progress("Extraindo áudio do vídeo…")
    media.extract_audio_16k(video_path, wav)
    model = _load_model(progress)
    total = media.duration(wav)
    # Decode with ffmpeg ourselves: avoids PyAV version mismatches inside faster-whisper.
    audio = media.decode_pcm(wav, sr=16000)
    segs_iter, _ = model.transcribe(audio, language="pt", vad_filter=True, word_timestamps=True,
                                    condition_on_previous_text=False)
    words = []
    for seg in segs_iter:
        frac = min(1.0, seg.end / max(total, 1))
        progress(f"Transcrevendo… {frac:.0%}", frac)
        for w in seg.words or []:
            words.append((round(w.start, 3), round(w.end, 3), w.word))
    return group_words(words), words


def group_words(words, max_len=12.0, gap=0.8) -> list[dict]:
    """Split into paragraphs (dubbing units): break on long pauses, sentence ends, commas in long runs, or max length."""
    segs, cur = [], []
    for i, (s, e, w) in enumerate(words):
        cur.append((s, e, w))
        nxt = words[i + 1] if i + 1 < len(words) else None
        dur = e - cur[0][0]
        ends_sentence = w.strip().endswith((".", "?", "!", "…"))
        ends_clause = w.strip().endswith((",", ";", ":"))
        pause = nxt is not None and nxt[0] - e >= gap
        if (nxt is None or pause or dur >= max_len or (ends_sentence and dur >= 4.0)
                or (ends_clause and dur >= 8.0)):
            segs.append({"id": len(segs) + 1, "start": round(cur[0][0], 3), "end": round(cur[-1][1], 3),
                         "text": "".join(x[2] for x in cur).strip()})
            cur = []
    return segs


def read_docx_text(path: str) -> str:
    import docx

    d = docx.Document(path)
    return "\n".join(p.text for p in d.paragraphs if p.text.strip())
