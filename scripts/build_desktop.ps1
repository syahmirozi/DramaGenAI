# Build the DramaGenAI desktop app: Tauri shell + React UI + frozen Python backend (PyInstaller) + ffmpeg.
# The installer runs on a PC without Python; Kokoro is left out (local-mode voices need a source install).
#   build.cmd               tests -> UI build -> installer: desktop\src-tauri\target\release\bundle\nsis\*-setup.exe
#   build.cmd -CheckOnly    tests -> UI build -> cargo check (no installer; safe for agents)
#   build.cmd -SkipTests
# Run the app without installing: desktop\src-tauri\target\release\dramagenai.exe (or `npm --prefix desktop run dev`).
# Needs: Rust (rustup, MSVC), Node 22, backend\.venv (Python 3.10). Logs: logs\build\build_<ts>.log

param([switch]$CheckOnly, [switch]$SkipTests)

# PowerShell 5.1: no "Stop" around native exes (they log to stderr); check $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
$env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"
$logDir = Join-Path $root "logs\build"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("build_{0}.log" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
Start-Transcript -Path $log | Out-Null

function Run($name, $dir, $exe, [string[]]$argv) {
    Write-Host "==> $name" -ForegroundColor Cyan
    Push-Location $dir
    & $exe @argv
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) {
        Write-Host "FAILED: $name (exit $code). Log: $log" -ForegroundColor Red
        Stop-Transcript | Out-Null
        exit 1
    }
}

if (-not $SkipTests) {
    Run "backend tests" (Join-Path $root "backend") $python @("-m", "pytest", "-q")
}
Run "UI build" (Join-Path $root "frontend") "npm.cmd" @("run", "build")
if ($CheckOnly) {
    Run "desktop shell (cargo check)" (Join-Path $root "desktop\src-tauri") "cargo" @("check")
} else {
    # self-contained backend (no Python needed on the target PC): dist-backend\dramagen-backend
    & $python -m PyInstaller --version 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { Run "install PyInstaller" $root $python @("-m", "pip", "install", "pyinstaller") }
    Run "freeze backend (PyInstaller)" $root $python @("-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
        "--distpath", "dist-backend", "--workpath", "build-backend", "scripts\backend.spec")
    if (-not (Test-Path (Join-Path $root "desktop\node_modules"))) {
        Run "desktop npm install" (Join-Path $root "desktop") "npm.cmd" @("install")
    }
    Run "desktop installer (tauri build)" (Join-Path $root "desktop") "npx.cmd" @("tauri", "build")
    Get-ChildItem (Join-Path $root "desktop\src-tauri\target\release\bundle\nsis") -Filter *.exe -ErrorAction SilentlyContinue |
        ForEach-Object { Write-Host "Installer: $($_.FullName)" -ForegroundColor Green }
}
Write-Host "Done. Log: $log" -ForegroundColor Green
Stop-Transcript | Out-Null
