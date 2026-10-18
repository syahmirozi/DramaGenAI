# Removes the DramaGenAI Windows services (run as Administrator). Your projects and models are untouched.
$ErrorActionPreference = "Stop"
Import-Module "C:\Program Files\Servy\Servy.psm1" -Force
foreach ($name in "DramaGen-API", "DramaGen-ComfyUI", "DramaGen-Ollama") {
    if (Get-Service $name -ErrorAction SilentlyContinue) {
        Stop-ServyService -Name $name -Quiet
        Uninstall-ServyService -Name $name -Quiet
        Write-Host "Removed $name"
    }
}

# Give the Ollama tray app its Startup shortcut back (moved away by install_ollama_service.ps1)
$backup = Join-Path $env:APPDATA "Ollama-startup-backup\Ollama.lnk"
$startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\Ollama.lnk"
if ((Test-Path $backup) -and -not (Test-Path $startup)) {
    Move-Item $backup $startup
    Write-Host "Restored the Ollama Startup shortcut (starts again at next login)"
}
