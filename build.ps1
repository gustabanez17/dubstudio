# Builds dist\dubstudio\dubstudio.exe (folder app: copy the whole folder to her PC).
# Run from a SHORT path (e.g. C:\dubstudio) - Windows' 260-char limit breaks the CUDA DLLs otherwise.
# .\build.ps1 -Installer  also makes dist\Dubstudio-Setup.exe (one file for people to download; needs Inno Setup 6)
# .\build.ps1 -Tauri      Rust window (shell\, needs Rust + C++ build tools) with the Python engine in backend\:
#                         dist\dubstudio\dubstudio.exe (Rust) + dist\dubstudio\backend\dubstudio-backend.exe
param([switch]$Installer, [switch]$Tauri)
$ErrorActionPreference = "Stop"
# pip, PyInstaller and cargo print their progress on stderr: Windows PowerShell 5.1 would stop on that when the
# output is redirected (e.g. to a log), so they run here and only a non-zero exit code counts as a failure
function Invoke-Tool([string]$What, [scriptblock]$Run) {
    $ErrorActionPreference = "Continue"
    & $Run 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE) { throw "$What falhou (código $LASTEXITCODE)." }
}
if (-not (Test-Path .venv)) {
    python -m venv .venv
    Invoke-Tool "pip install" { .\.venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt }
}

New-Item -ItemType Directory -Force bin | Out-Null
foreach ($exe in "ffmpeg", "ffprobe") {
    if (-not (Test-Path "bin\$exe.exe")) { Copy-Item (Get-Command $exe).Source "bin\$exe.exe" }
}

# Tauri: the engine is a console program (its stdin/stdout talk to the Rust window, which hides the console)
$pyName = if ($Tauri) { "dubstudio-backend" } else { "dubstudio" }
$pyMode = if ($Tauri) { "--console" } else { "--windowed" }
Invoke-Tool "PyInstaller" { .\.venv\Scripts\pyinstaller --noconfirm --clean $pyMode --name $pyName --icon ui\img\icon.ico `
    --add-data "ui;ui" --add-data "bin;bin" `
    --collect-all faster_whisper --collect-all ctranslate2 `
    --collect-binaries nvidia.cublas --collect-binaries nvidia.cudnn `
    --collect-submodules yt_dlp --collect-all webview --collect-submodules app `
    --hidden-import difflib --hidden-import unicodedata --hidden-import zipfile --hidden-import hashlib --hidden-import csv `
    --hidden-import html --hidden-import html.parser --hidden-import xml.etree.ElementTree --hidden-import concurrent.futures `
    --hidden-import statistics --hidden-import dataclasses --hidden-import email.mime.multipart --hidden-import email.mime.application `
    dubstudio.py }

if ($Tauri) {
    if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) { throw "Instale o Rust: winget install Rustlang.Rustup" }
    Push-Location shell
    try { Invoke-Tool "A janela em Rust (cargo build)" { cargo build --release } } finally { Pop-Location }
    Remove-Item -Recurse -Force dist\dubstudio -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force dist\dubstudio | Out-Null
    Move-Item dist\dubstudio-backend dist\dubstudio\backend
    Copy-Item shell\target\release\dubstudio.exe dist\dubstudio\dubstudio.exe
}
Write-Host "Pronto: dist\dubstudio\dubstudio.exe"

if ($Installer) {
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "Instale o Inno Setup: winget install JRSoftware.InnoSetup" }
    $ver = [regex]::Match((Get-Content app\version.py -Raw), 'VERSION = "([^"]+)"').Groups[1].Value
    & $iscc /Q "/DAppVersion=$ver" "/DSrc=dist\dubstudio" installer.iss
    if ($LASTEXITCODE) { throw "Inno Setup falhou." }
    Write-Host "Pronto: dist\Dubstudio-Setup.exe ($ver)"
}
