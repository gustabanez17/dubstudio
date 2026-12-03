# Builds dist\dubstudio\dubstudio.exe (folder app: copy the whole folder to her PC).
# Run from a SHORT path (e.g. C:\dubstudio) - Windows' 260-char limit breaks the CUDA DLLs otherwise.
$ErrorActionPreference = "Stop"
if (-not (Test-Path .venv)) { python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt }

New-Item -ItemType Directory -Force bin | Out-Null
foreach ($exe in "ffmpeg", "ffprobe") {
    if (-not (Test-Path "bin\$exe.exe")) { Copy-Item (Get-Command $exe).Source "bin\$exe.exe" }
}

.\.venv\Scripts\pyinstaller --noconfirm --clean --windowed --name dubstudio --icon ui\img\icon.ico `
    --add-data "ui;ui" --add-data "bin;bin" `
    --collect-all faster_whisper --collect-all ctranslate2 `
    --collect-binaries nvidia.cublas --collect-binaries nvidia.cudnn `
    --collect-submodules yt_dlp --collect-all webview --collect-submodules app `
    --hidden-import difflib --hidden-import unicodedata --hidden-import zipfile --hidden-import hashlib --hidden-import csv `
    --hidden-import html --hidden-import html.parser --hidden-import xml.etree.ElementTree --hidden-import concurrent.futures `
    --hidden-import statistics --hidden-import dataclasses --hidden-import email.mime.multipart --hidden-import email.mime.application `
    dubstudio.py

Write-Host "Pronto: dist\dubstudio\dubstudio.exe"
