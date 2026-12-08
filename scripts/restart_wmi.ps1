# Restarts the Windows Management Instrumentation service (run as Administrator).
# Needed when WMI hangs (e.g. after the PC ran out of memory): Python 3.13 asks WMI for the CPU type when
# torch loads, so ComfyUI hangs at startup without logging anything. A reboot fixes it too.
#   powershell -ExecutionPolicy Bypass -File scripts\restart_wmi.ps1
Restart-Service -Name Winmgmt -Force
Start-Sleep -Seconds 3
$t = Measure-Command { Get-CimInstance Win32_Processor | Out-Null }
Write-Host ("WMI answers again ({0:N1} s). Now restart DramaGenAI or press Start in it." -f $t.TotalSeconds)
