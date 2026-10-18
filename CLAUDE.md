# CLAUDE.md — DramaGenAI

@AGENTS.md

Project status, roadmap and open decisions: @docs/PROJECT_OVERVIEW.md

## Working with this user

- **Long tasks:** before starting one (big downloads, multi-stage builds, benchmark runs), ask whether to use **sub-agents or inline**.
- **Never delete or overwrite files the user edited manually.** If unsure who touched a file, leave it and ask.
- **Progress:** keep it quiet while working (short status lines only). Explain in a summary at the end.
- **Formatting:**
  - comparisons → **tables**
  - lists → **bullets**
  - anything structural (architecture, pipelines, flows) → **mermaid flowcharts**
- **Remote Control:** the user often works over Remote Control from a phone. Put any question in the closing message, and link the result pages, e.g. `http://192.168.0.212:8000/files/<id>/compare/index.html`.
- **Model choice:** the user prefers **quality over speed** for video, and decides the "best" model themselves from side-by-side comparisons. Produce comparisons (`app.compare`) rather than declaring a winner.

## Things Claude must not do here

- **Admin and system changes:** don't run admin or system-changing commands yourself. That covers Windows services (Servy), firewall rules, startup entries and network settings. Write a script under `scripts/` and give the user the one command to run in an Administrator PowerShell. Examples: `install_services.ps1`, `install_ollama_service.ps1`.
- **Port conflicts:** don't start background copies of the API, ComfyUI or Ollama. The services own ports 8000, 8188 and 11434. For one-off GPU jobs (compare, smoke tests), call the running services.
- **Secrets:** never put credentials into commands, URLs or logs. That includes HF_TOKEN and the OpenAI key.

## Handy checks

```powershell
Get-Service DramaGen-* | Format-Table Name, Status
Invoke-RestMethod http://127.0.0.1:8000/api/health   # {script_provider, ollama, comfyui}
Get-Content logs\api.err.log -Tail 30
Get-Content logs\comfyui.err.log -Tail 30            # ComfyUI logs to stderr; "loaded partially" = offloading to RAM
```
