# Installs DramaGenAI as two Windows services with Servy (run once, as Administrator):
#   DramaGen-ComfyUI  -> ComfyUI on 127.0.0.1:8188   (GPU image/video worker)
#   DramaGen-API      -> backend + web UI on 0.0.0.0:8000 (phones on the LAN)
# Both start automatically at boot and restart if they crash. Logs go to D:\AI Project\DramaGenAI\logs.
#
#   Right-click PowerShell -> Run as administrator, then:
#   powershell -ExecutionPolicy Bypass -File "D:\AI Project\DramaGenAI\scripts\install_services.ps1"
#
# Re-running replaces the existing services. Uninstall: scripts\uninstall_services.ps1
# Ollama is NOT included: keep the Ollama tray app running (Startup) as you do now.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "logs"
New-Item -ItemType Directory -Force $logs | Out-Null

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an Administrator PowerShell."
}

Import-Module "C:\Program Files\Servy\Servy.psm1" -Force
Set-ServyConfig -TimeoutSeconds 120

# Stop anything already holding the ports (e.g. a manual start_all.ps1 run)
foreach ($port in 8188, 8000) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

# Services run as LocalSystem, so point Hugging Face at your existing cache (Kokoro voices)
# instead of re-downloading into the system profile. HF_TOKEN is machine-wide already.
$hfHome = Join-Path $env:USERPROFILE ".cache\huggingface"

$common = @{
    Quiet                   = $true
    StartupType             = "Automatic"
    EnableSizeRotation      = $true
    RotationSize            = 10
    MaxRotations            = 5
    RecoveryAction          = "RestartService"
    MaxRestartAttempts      = 5
    StartTimeout            = 60
    StopTimeout             = 30
}

foreach ($name in "DramaGen-API", "DramaGen-ComfyUI") {
    if (Get-Service $name -ErrorAction SilentlyContinue) {
        Write-Host "Removing old $name..."
        Uninstall-ServyService -Name $name -Quiet
    }
}

Write-Host "Installing DramaGen-ComfyUI..."
Install-ServyService @common `
    -Name "DramaGen-ComfyUI" `
    -DisplayName "DramaGen - ComfyUI" `
    -Description "ComfyUI GPU worker for DramaGenAI (127.0.0.1:8188)" `
    -Path "D:\ComfyUI\venv\Scripts\python.exe" `
    -StartupDir "D:\ComfyUI" `
    -Params "main.py --listen 127.0.0.1 --port 8188" `
    -Stdout (Join-Path $logs "comfyui.log") `
    -Stderr (Join-Path $logs "comfyui.err.log") `
    -EnvVars "HF_HOME=$hfHome; PYTHONIOENCODING=utf-8;" `
    -EnableHealth `
    -HeartbeatInterval 30 `
    -MaxFailedChecks 3

Write-Host "Installing DramaGen-API..."
Install-ServyService @common `
    -Name "DramaGen-API" `
    -DisplayName "DramaGen - API and web UI" `
    -Description "DramaGenAI backend and web UI (http://<this PC>:8000)" `
    -Path (Join-Path $root "backend\.venv\Scripts\python.exe") `
    -StartupDir (Join-Path $root "backend") `
    -Params "-m uvicorn app.main:app --host 0.0.0.0 --port 8000" `
    -Stdout (Join-Path $logs "api.log") `
    -Stderr (Join-Path $logs "api.err.log") `
    -EnvVars "HF_HOME=$hfHome; PYTHONIOENCODING=utf-8;" `
    -EnableHealth `
    -HeartbeatInterval 30 `
    -MaxFailedChecks 3 `
    -Deps "Tcpip;Dnscache"

Start-ServyService -Name "DramaGen-ComfyUI" -Quiet
Start-ServyService -Name "DramaGen-API" -Quiet

Write-Host "Waiting for the API..."
for ($i = 0; $i -lt 90; $i++) {
    try { Invoke-WebRequest "http://127.0.0.1:8000/api/health" -UseBasicParsing -TimeoutSec 2 | Out-Null; break }
    catch { Start-Sleep 1 }
}
Get-Service DramaGen-* | Format-Table Name, Status, StartType -AutoSize
Write-Host "Open http://127.0.0.1:8000 (or http://<this PC>:8000 from your phone)." -ForegroundColor Green
