# Start the web app from a source folder on Windows without installing anything system-wide.
# Everything it downloads stays in this folder: .runtime\ (uv, Python, packages), resources\ffmpeg, data\.
# ASCII only: Windows PowerShell 5.1 misreads UTF-8 files without a BOM.
param([int]$Port = 8000, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$runtime = Join-Path $root '.runtime'
New-Item -ItemType Directory -Force -Path $runtime, (Join-Path $root 'data') | Out-Null

$uvVersion = '0.9.7'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'python'
$env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache'

function Get-Checked([string]$Url, [string]$Sha256, [string]$Target) {
    Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Target
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $Target).Hash
    if ($actual -ne $Sha256) { Remove-Item -LiteralPath $Target; throw "Checksum mismatch: $Url" }
}
function Assert-Exit([string]$Step) { if ($LASTEXITCODE) { throw "$Step failed (exit $LASTEXITCODE)" } }

if (-not (Test-Path 'frontend\dist\index.html')) {
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw 'frontend\dist is missing. Use the packaged zip, or install Node.js to build it.' }
    Push-Location frontend
    npm.cmd ci --no-audit --no-fund; Assert-Exit 'npm ci'
    npm.cmd run build; Assert-Exit 'npm run build'
    Pop-Location
}

$uv = Join-Path $runtime 'uv.exe'
if (-not (Test-Path $uv)) {
    Write-Host '[1/3] Downloading uv...'
    $base = "https://github.com/astral-sh/uv/releases/download/$uvVersion/uv-x86_64-pc-windows-msvc.zip"
    $zip = Join-Path $runtime 'uv.zip'
    Get-Checked $base '5d250c32d3604e28dbe18dc65c668ff628c53e00dde2c642576e831e4a60da64' $zip
    Expand-Archive -Force -LiteralPath $zip -DestinationPath $runtime
    Remove-Item -LiteralPath $zip
}

# The stamp changes with requirements.txt, so an updated source folder reinstalls its packages.
$python = Join-Path $runtime 'venv\Scripts\python.exe'
$stamp = Join-Path $runtime 'installed.txt'
$wanted = (Get-FileHash -Algorithm SHA256 -LiteralPath 'requirements.txt').Hash
if (-not (Test-Path $python) -or -not (Test-Path $stamp) -or (Get-Content $stamp) -ne $wanted) {
    Write-Host '[2/3] Installing Python and packages. This can take several minutes...'
    & $uv venv --seed --clear --managed-python --python 3.12 (Join-Path $runtime 'venv'); Assert-Exit 'uv venv'
    & $uv pip install --python $python -r requirements.txt 'opencv-python-headless>=4.10,<5'; Assert-Exit 'uv pip install'
    Set-Content -LiteralPath $stamp -Value $wanted
}

if (-not (Test-Path 'resources\ffmpeg\ffprobe.exe')) {
    Write-Host '[3/3] Downloading ffmpeg...'
    $pin = @{}
    foreach ($line in Get-Content 'scripts\ffmpeg-win64.env') { if ($line -match '^(FFMPEG_\w+)=(\S+)$') { $pin[$Matches[1]] = $Matches[2] } }
    $zip = Join-Path $runtime 'ffmpeg.zip'
    $unpacked = Join-Path $runtime 'ffmpeg'
    Get-Checked $pin.FFMPEG_URL $pin.FFMPEG_SHA256 $zip
    Expand-Archive -Force -LiteralPath $zip -DestinationPath $unpacked
    New-Item -ItemType Directory -Force -Path 'resources\ffmpeg' | Out-Null
    foreach ($name in 'ffmpeg.exe', 'ffprobe.exe') {
        Get-ChildItem -Recurse -LiteralPath $unpacked -Filter $name | Select-Object -First 1 | Copy-Item -Destination 'resources\ffmpeg'
    }
    Remove-Item -Recurse -Force -LiteralPath $zip, $unpacked
}

$env:PYTHONUTF8 = '1'
$env:AUTOCLIP_DATA_DIR = Join-Path $root 'data'
$url = "http://127.0.0.1:$Port"
if (-not $NoBrowser) {
    # Open the page once the server answers.
    $wait = "for (`$i = 0; `$i -lt 90; `$i++) { try { Invoke-WebRequest -UseBasicParsing '$url/health' | Out-Null; Start-Process '$url/#/auto-edit'; break } catch { Start-Sleep 1 } }"
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $wait
}
Write-Host "Running at $url/#/auto-edit - keep this window open. Close it to stop the app."
& $python -m backend.main --port $Port
exit $LASTEXITCODE
