"""ffmpeg helpers: probing, audio extraction, time-stretch and track assembly."""
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

SR = 44100
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: no console flashes


def _bin(name: str) -> str:
    # Bundled next to the .exe (PyInstaller) or found on PATH.
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for cand in (base / "bin" / f"{name}.exe", base / f"{name}.exe"):
        if cand.exists():
            return str(cand)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name} não encontrado. Instale o FFmpeg.")
    return found


def run(args, **kw):
    return subprocess.run(args, capture_output=True, check=True, creationflags=_NO_WINDOW, **kw)


def probe(path: str) -> dict:
    out = run([_bin("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path]).stdout
    info = json.loads(out)
    res = {"duration": float(info["format"].get("duration", 0)), "fps": None, "width": None, "height": None}
    for s in info["streams"]:
        if s["codec_type"] == "video" and res["fps"] is None:
            num, den = s.get("r_frame_rate", "30/1").split("/")
            res["fps"] = float(num) / float(den or 1)
            res["width"], res["height"] = s.get("width"), s.get("height")
    return res


def duration(path: str) -> float:
    return probe(path)["duration"]


def extract_audio_16k(video: str, out_wav: str) -> str:
    run([_bin("ffmpeg"), "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000", out_wav])
    return out_wav


def time_stretch(src: str, dst: str, factor: float) -> str:
    """factor > 1 speeds up (shorter). ffmpeg atempo keeps pitch."""
    run([_bin("ffmpeg"), "-y", "-i", src, "-filter:a", f"atempo={factor:.4f}", dst])
    return dst


def decode_pcm(path: str, sr: int = SR) -> np.ndarray:
    out = run([_bin("ffmpeg"), "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"]).stdout
    return np.frombuffer(out, dtype=np.float32)


def assemble_track(clips: list[tuple[float, str]], total_seconds: float, out_wav: str, out_m4a: str | None = None):
    """Place each (start_seconds, file) on a silent timeline the length of the video."""
    track = np.zeros(int(total_seconds * SR) + SR, dtype=np.float32)
    for start, path in clips:
        pcm = decode_pcm(path)
        i = int(start * SR)
        end = min(len(track), i + len(pcm))
        track[i:end] += pcm[: end - i]
    track = np.clip(track, -1.0, 1.0)
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((track * 32767).astype(np.int16).tobytes())
    if out_m4a:
        run([_bin("ffmpeg"), "-y", "-i", out_wav, "-c:a", "aac", "-b:a", "192k", out_m4a])
    return out_wav


def download_fraction(d: dict) -> float | None:
    """0..1 of a yt-dlp progress hook, counting the video and audio files of a merged download as one."""
    total = d.get("total_bytes") or d.get("total_bytes_estimate")
    if not total:
        return None
    info = d.get("info_dict") or {}
    ids = [f.get("format_id") for f in info.get("requested_formats") or []] or [info.get("format_id")]
    i = ids.index(info.get("format_id")) if info.get("format_id") in ids else 0
    return min(1.0, (i + min(1.0, d.get("downloaded_bytes", 0) / total)) / len(ids))


def download_video(url: str, out_dir: Path, progress=lambda m, frac=None: None) -> dict:
    """Download a YouTube video (<=1080p mp4) with yt-dlp. Returns {path, title}.
    progress(message, fraction 0..1 or None)."""
    import yt_dlp

    progress("Conectando ao YouTube…")

    def hook(d):
        if d.get("status") == "downloading":
            frac = download_fraction(d)
            progress(f"Baixando o vídeo… {frac:.0%}" if frac is not None else "Baixando o vídeo…", frac)
        elif d.get("status") == "finished" and download_fraction(d) in (None, 1.0):
            progress("Juntando imagem e som do vídeo…", 1.0)

    opts = {
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / "video.%(ext)s"),
        "ffmpeg_location": str(Path(_bin("ffmpeg")).parent),
        "quiet": True, "no_warnings": True, "noplaylist": True, "progress_hooks": [hook],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    path = (info.get("requested_downloads") or [{}])[0].get("filepath") or str(out_dir / "video.mp4")
    return {"path": path, "title": info.get("title") or "Vídeo"}
