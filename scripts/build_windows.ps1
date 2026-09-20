param(
    [switch]$SkipTests,
    [switch]$NoZip
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "== Support-Agent Windows desktop build ==" -ForegroundColor Cyan

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python was not found on PATH. Install Python 3.12+ first."
}

python -c "import sys; assert sys.version_info >= (3, 12), 'Python 3.12+ required'"
python -m pip install --upgrade pip
python -m pip install -e ".[dev,build]"
python -m pip check

if (-not $SkipTests) {
    Write-Host "Running tests..." -ForegroundColor Cyan
    $env:QT_QPA_PLATFORM = "offscreen"
    python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed; build stopped." }
}

Remove-Item -Recurse -Force build -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force dist\Support-Agent -ErrorAction SilentlyContinue
Remove-Item -Force dist\Support-Agent-windows-x64.zip -ErrorAction SilentlyContinue
Remove-Item -Force dist\Support-Agent-windows-x64.sha256 -ErrorAction SilentlyContinue

Write-Host "Building native desktop app..." -ForegroundColor Cyan
python -m PyInstaller --noconfirm --clean packaging\Support-Agent.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$Exe = Join-Path $Root "dist\Support-Agent\Support-Agent.exe"
if (-not (Test-Path $Exe)) {
    throw "Build completed without the expected executable: $Exe"
}

if (-not $NoZip) {
    Write-Host "Creating portable ZIP..." -ForegroundColor Cyan
    $Zip = Join-Path $Root "dist\Support-Agent-windows-x64.zip"
    $Checksum = Join-Path $Root "dist\Support-Agent-windows-x64.sha256"
    Compress-Archive -Path "dist\Support-Agent\*" -DestinationPath $Zip -Force
    $Hash = (Get-FileHash $Zip -Algorithm SHA256).Hash.ToLower()
    "$Hash  Support-Agent-windows-x64.zip" | Set-Content $Checksum
}

Write-Host ""
Write-Host "Build ready:" -ForegroundColor Green
Write-Host "  $Exe"
if (-not $NoZip) {
    Write-Host "  $(Join-Path $Root 'dist\Support-Agent-windows-x64.zip')"
    Write-Host "  $(Join-Path $Root 'dist\Support-Agent-windows-x64.sha256')"
}
Write-Host ""
Write-Host "Run Support-Agent.exe directly for the first endpoint test." -ForegroundColor Green
