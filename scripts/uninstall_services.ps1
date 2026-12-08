# Removes the old DramaGenAI Windows services (run once, as Administrator). Projects and models are untouched.
# The desktop app replaces them: it starts Ollama + ComfyUI itself in local mode and stops them on exit.
$ErrorActionPreference = "Stop"
Import-Module "C:\Program Files\Servy\Servy.psm1" -Force
foreach ($name in "DramaGen-API", "DramaGen-ComfyUI", "DramaGen-Ollama") {
    if (Get-Service $name -ErrorAction SilentlyContinue) {
        Stop-ServyService -Name $name -Quiet
        Uninstall-ServyService -Name $name -Quiet
        Write-Host "Removed $name"
    }
}

# The desktop app now starts Ollama itself (local mode only), so the Ollama tray app is NOT restored at
# login: it would keep Ollama running idle. Its old shortcut stays in %APPDATA%\Ollama-startup-backup.
Write-Host "Done. Start DramaGenAI from the desktop app (installer from build.cmd, or desktop\src-tauri\target\release\dramagenai.exe)."
