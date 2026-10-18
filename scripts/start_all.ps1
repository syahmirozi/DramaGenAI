# Start everything DramaGenAI needs, each in its own window, then open the UI.
#   ComfyUI  -> http://127.0.0.1:8188
#   Backend  -> http://0.0.0.0:8000  (serves the built UI; reachable from phones on the LAN)
# Ollama is expected to be running already (tray app / service).
# For UI development with hot reload instead:  cd frontend; npm run dev  -> http://localhost:5173

$root = Split-Path -Parent $PSScriptRoot

function Test-Url($url) {
    try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 2 | Out-Null; return $true } catch { return $false }
}

if (-not (Test-Url "http://127.0.0.1:11434/api/tags")) {
    Write-Host "Starting Ollama..."
    Start-Process ollama -ArgumentList "serve" -WindowStyle Minimized
}

if (-not (Test-Url "http://127.0.0.1:8188/system_stats")) {
    Write-Host "Starting ComfyUI..."
    Start-Process powershell -ArgumentList "-NoExit", "-File", "`"$root\scripts\start_comfyui.ps1`""
}

if (-not (Test-Path "$root\frontend\dist\index.html")) {
    Write-Host "Building UI..."
    Push-Location "$root\frontend"; npm install; npm run build; Pop-Location
}

if (-not (Test-Url "http://127.0.0.1:8000/api/health")) {
    Write-Host "Starting backend..."
    Start-Process powershell -ArgumentList "-NoExit", "-Command",
        "Set-Location `"$root\backend`"; .\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000"
}

Write-Host "Waiting for backend..."
for ($i = 0; $i -lt 60 -and -not (Test-Url "http://127.0.0.1:8000/api/health"); $i++) { Start-Sleep 1 }
Start-Process "http://127.0.0.1:8000"

# LAN address for phones on the same Wi-Fi (needs the firewall rule from PLAN.md)
$lan = Get-NetIPAddress -AddressFamily IPv4 -PrefixOrigin Dhcp -ErrorAction SilentlyContinue | Select-Object -First 1
if ($lan) { Write-Host "`nOn your phone: http://$($lan.IPAddress):8000`n" -ForegroundColor Green }
