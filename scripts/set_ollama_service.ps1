# Turns the local Ollama service on or off (run as Administrator).
#   -Mode Off  : stop DramaGen-Ollama and keep it from starting at boot (scripts + keyframe checks run on a server)
#   -Mode Auto : start it and start it at boot again (something in Settings uses local Ollama)
#
# The API does this by itself when you switch Settings -> Language models (it runs as LocalSystem);
# this script is the fallback when that fails, e.g. while the API was started by hand.
#
#   powershell -ExecutionPolicy Bypass -File "D:\Project 2\DramaGenAI\scripts\set_ollama_service.ps1" -Mode Off

param([ValidateSet("Auto", "Off")][string]$Mode = "Off")

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an Administrator PowerShell."
}
$name = "DramaGen-Ollama"
if (-not (Get-Service $name -ErrorAction SilentlyContinue)) { throw "Service $name is not installed." }

if ($Mode -eq "Off") {
    Stop-Service $name -ErrorAction SilentlyContinue
    Set-Service $name -StartupType Manual
} else {
    Set-Service $name -StartupType Automatic
    Start-Service $name
}
Get-Service $name | Format-Table Name, Status, StartType -AutoSize
