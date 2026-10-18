# Installs Ollama as a Windows service with Servy (run once, as Administrator):
#   DramaGen-Ollama -> `ollama serve` on 127.0.0.1:11434, starts at boot, restarts on crash.
#
#   Right-click PowerShell -> Run as administrator, then:
#   powershell -ExecutionPolicy Bypass -File "D:\AI Project\DramaGenAI\scripts\install_ollama_service.ps1"
#
# What it changes:
#   - Stops the Ollama tray app and moves its Startup shortcut to %APPDATA%\Ollama-startup-backup
#     (the tray app would otherwise start a second `ollama serve` on the same port at login).
#   - Points the service at your existing models (C:\Users\<you>\.ollama\models), so nothing is re-downloaded.
# Undo: scripts\uninstall_services.ps1 (removes the service and restores the Startup shortcut).
# Note: the tray app also did Ollama's auto-updates; with the service, update by re-running the Ollama
# installer, then restart the service (Servy Manager or `Restart-Service DramaGen-Ollama`).

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "logs"
New-Item -ItemType Directory -Force $logs | Out-Null

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an Administrator PowerShell."
}

$ollamaExe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
if (-not (Test-Path $ollamaExe)) { throw "ollama.exe not found at $ollamaExe" }
$models = Join-Path $env:USERPROFILE ".ollama\models"

Import-Module "C:\Program Files\Servy\Servy.psm1" -Force
Set-ServyConfig -TimeoutSeconds 120

# 1. Stop the tray app + its server and keep it from starting at login (reversible)
Get-Process "ollama app", "ollama" -ErrorAction SilentlyContinue | Stop-Process -Force
$startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\Ollama.lnk"
if (Test-Path $startup) {
    $backup = Join-Path $env:APPDATA "Ollama-startup-backup"
    New-Item -ItemType Directory -Force $backup | Out-Null
    Move-Item $startup (Join-Path $backup "Ollama.lnk") -Force
    Write-Host "Moved the Ollama Startup shortcut to $backup"
}

# 2. (Re)install the service
if (Get-Service "DramaGen-Ollama" -ErrorAction SilentlyContinue) {
    Write-Host "Removing old DramaGen-Ollama..."
    Uninstall-ServyService -Name "DramaGen-Ollama" -Quiet
}

Write-Host "Installing DramaGen-Ollama..."
Install-ServyService -Quiet `
    -Name "DramaGen-Ollama" `
    -DisplayName "DramaGen - Ollama" `
    -Description "Ollama LLM server for DramaGenAI scripts and image checks (127.0.0.1:11434)" `
    -Path $ollamaExe `
    -StartupDir (Split-Path $ollamaExe) `
    -Params "serve" `
    -StartupType "Automatic" `
    -Stdout (Join-Path $logs "ollama.log") `
    -Stderr (Join-Path $logs "ollama.err.log") `
    -EnableSizeRotation -RotationSize 10 -MaxRotations 5 `
    -EnableHealth -HeartbeatInterval 30 -MaxFailedChecks 3 `
    -RecoveryAction "RestartService" -MaxRestartAttempts 5 `
    -StartTimeout 60 -StopTimeout 30 `
    -EnvVars "OLLAMA_HOST=127.0.0.1:11434; OLLAMA_MODELS=$models; OLLAMA_KEEP_ALIVE=5m;" `
    -Deps "Tcpip;Dnscache"

Start-ServyService -Name "DramaGen-Ollama" -Quiet

Write-Host "Waiting for Ollama..."
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    try { $tags = Invoke-RestMethod "http://127.0.0.1:11434/api/tags" -TimeoutSec 2; $ok = $true; break }
    catch { Start-Sleep 1 }
}
Get-Service DramaGen-* | Format-Table Name, Status, StartType -AutoSize
if ($ok) {
    Write-Host ("Ollama is up with models: " + (($tags.models | ForEach-Object name) -join ", ")) -ForegroundColor Green
} else {
    Write-Host "Ollama did not answer yet; check $logs\ollama.err.log" -ForegroundColor Yellow
}
