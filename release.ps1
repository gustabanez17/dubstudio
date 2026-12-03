# Publishes a new version to the app: .\release.ps1 1.0.1 "o que mudou"
# Bumps app/version.py, commits, tags and pushes. GitHub Actions then builds the update and the app offers it.
param([Parameter(Mandatory)][string]$Version, [string]$Message = "")
$ErrorActionPreference = "Stop"
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Use o formato 1.2.3" }
if ((git rev-parse --abbrev-ref HEAD) -ne "main") { throw "Publique a partir da branch main." }
# Run the tests here first: if they fail on GitHub instead, the version tag is already used and nothing is published
$py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
# (no stderr redirection: with ErrorActionPreference Stop, Windows PowerShell would turn it into an error)
$hasPytest = $false
if (Get-Command $py -ErrorAction SilentlyContinue) {
    & $py -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('pytest') else 1)"
    $hasPytest = $LASTEXITCODE -eq 0
}
if ($hasPytest) {
    & $py -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Os testes falharam. Corrija antes de publicar." }
} else {
    Write-Warning "pytest não instalado (pip install -r requirements-test.txt): os testes rodam só no GitHub."
}
$f = "app\version.py"
$c = [IO.File]::ReadAllText((Resolve-Path $f)) -replace 'VERSION = "[^"]+"', "VERSION = `"$Version`""
[IO.File]::WriteAllText((Resolve-Path $f), $c, (New-Object Text.UTF8Encoding $false))
git add -A
git commit -m "Versão $Version$(if ($Message) { ": $Message" })"
git tag -a "v$Version" -m "DubStudio $Version $Message"
git push origin main
git push origin "v$Version"
Write-Host "Publicado. Em ~1 minuto o app mostra a atualização $Version (Configurações → Atualizações)."
