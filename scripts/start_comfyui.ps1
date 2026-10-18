# Start ComfyUI for DramaGenAI (API on http://127.0.0.1:8188)
# (No $ErrorActionPreference = "Stop": ComfyUI logs to stderr, which PS 5.1 would treat as fatal.)
Set-Location D:\ComfyUI
& D:\ComfyUI\venv\Scripts\python.exe main.py --listen 127.0.0.1 --port 8188 --preview-method auto @args
