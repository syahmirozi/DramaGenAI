# AGENTS.md — DramaGenAI

Guide for any AI coding agent (Claude Code, Codex, Cursor, …) working in this repo.
Status, roadmap and decisions: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md). Build history and benchmarks: [PLAN.md](PLAN.md).

## What this is

A **local AI short-drama generator**: premise → script → character portraits → keyframes → video clips → voices → a vertical 1080×1920 MP4 with subtitles. Everything runs on one Windows PC by default. Optional: ChatGPT (OpenAI API key) can write the scripts, and the user's own **inference servers** (2× DGX Spark with vLLM / vLLM-Omni on the LAN) can write scripts, check keyframes and render video. A web UI, built phone-first, is served on the LAN.

```mermaid
flowchart LR
  UI[React UI<br/>frontend/dist] <-->|REST + WS /ws/jobs| API[FastAPI backend<br/>:8000]
  API --> OL[Ollama :11434<br/>qwen2.5:14b script, qwen2.5vl:7b QC]
  API -.optional.-> OAI[OpenAI API<br/>script writer]
  API -.optional.-> SRV[Inference servers<br/>vLLM / vLLM-Omni, e.g. DGX Spark<br/>chat, vision, /v1/videos]
  API -->|API-format workflows| CU[ComfyUI :8188<br/>SDXL, IPAdapter, Wan, LTX]
  API --> TTS[Kokoro TTS<br/>in-process, CPU]
  API --> FF[ffmpeg assembly]
  API --> FS[(projects/&lt;id&gt;/project.json + media)]
```

### Pipeline stages (`backend/app/pipeline/`)

| Stage | File | Engine | Output |
|---|---|---|---|
| script | `script.py` | Ollama (or OpenAI); 2 schema-constrained calls (outline+beats → shot list) with issue-feedback retries | `Story` in project.json |
| portraits (sheets) | `sheets.py` | LLM tags, then SDXL: face close-up → full-body front (face IPA) → back (outfit IPA) + side-by-side composite, per character look | `characters/<cid>_<look>_<view>_<seed>.png` |
| keyframes | `visuals.py` | SDXL + per-person region prompts (tags) + IPAdapter face (sheet face) and outfit (sheet front) in strip masks, from 30% of the steps; collage check; qwen2.5vl QC incl. identity vs the sheet, retry ≤2 | `keyframes/<shot>_<seed>.png` |
| voices | `voice.py` | Kokoro (CPU) | `audio/<shot>_<n>.wav` |
| clips | `motion.py` | Video model from `VIDEO_MODELS` (see below) | `clips/<shot>_<model>_<seed>.mp4` |
| assemble | `assemble.py` | ffmpeg: per-shot segments → concat → voice timeline + ASS subtitles + optional music | `output/<timestamp>.mp4` |
| all | `runner.py` | Fills in whatever is missing, then assembles | — |
| series | `series.py` | Series bible (outline/extend), series portraits, cover; episode scripts with series context | `<sid>/series.json`, `characters/`, `covers/` |
| edit | `../editor.py` | Edit list over the assembled cut's clean copy (`output/<ts>.clean.mp4` + `.captions.json`): per-clip segments (trim, speed via setpts/atempo, filter, freeze) → xfade/concat chain → ASS texts + re-timed captions | `output/edit_<ts>.mp4` (+ captions), becomes `publish.source` |
| publish | `../publish.py` | Checks, intro/outro cards + trim, SRT, package zip, cleanup (`.trash/`) | `publish/<ts>.mp4`, `<sid>/package/*.zip` |

### Series and episodes

```
projects/<id>/project.json                   standalone drama (older projects)
projects/<sid>/series.json                   bible: title, synopsis, storyline (per-episode plan), characters, cover
projects/<sid>/episodes/epNN/project.json    episode = normal Project, id "<sid>-epNN" (storage.project_dir resolves it)
```

Episode scripts use the bible + a recap of earlier episodes + this and the next plan; characters/voices come from the series. Reference sheets and location plates live at series level (`characters/`, `locations/`) and are copied into the episode before keyframes (`sheets.ensure_episode_refs`). Characters have `looks` (outfit/age variants); a scene picks one per character (`Scene.looks`). Scenes link to series `locations` by normalized name. Every stage writes `metrics.step(...)` records to `data/metrics.jsonl` (Analytics page).

### Video modes (`project.video_mode`)

| Key | Model | Output | Approx time per 4 s clip (RTX 3060) |
|---|---|---|---|
| `kenburns` | ffmpeg pan/zoom on keyframe | — | seconds |
| `wan5b` | Wan 2.2 TI2V 5B fp8, 12 steps (default) | 480×864 @24 (capped 3 s) | ~4 min |
| `wan14b` | Wan 2.2 I2V A14B GGUF Q4_K_S ×2 + Lightning 4-step LoRAs | 480×864 @16 | ~8 min |
| `ltx23` | LTX-2.3 distilled Q4_K_M GGUF + Gemma-3 12B GGUF, 2-stage (x2 latent upscale), **with audio** | 576×1024 @24 | ~7 min |
| `fal_kling3_scene`, `fal_seedance2_scene` | **Cloud scene mode** (`pipeline/scene_clips.py`): one clip per scene (chunks ≤15 s), character sheets as references, dialogue spoken by the model with lip-sync; shots point at their window (`clip_offset_s`), assembly uses the clip's audio (`clip_audio`) | 720p | paid per clip |
| `fal_*`, custom | **Cloud** (`cloud_video.py`): fal.ai / Replicate, e.g. Seedance 2.0, Kling 3.0, Veo 3.1 Fast, Hailuo 02; custom models from Settings | provider's | ~1–3 min, paid per clip |
| `srv_<model>`, `srv_<model>_scene` | **Inference server** (`cloud_video.server_models`): video models switched on in Settings → Inference servers; vLLM-Omni `/v1/videos` multipart jobs. MiniMax H3 / FastH3 Omni = Ref2VA (references "Picture 1..", 768×1344, 4–15 s, with sound), per shot or per scene (`h3_ref`). Same model on several servers = clips in parallel | 768×1344 @24 (H3) | ~4–8 min per 4–5 s clip on one DGX Spark, free |

Legacy value `"wan"` is aliased to `wan5b` in `schemas.py`. `video_mode` is any key from `motion.video_modes()` (checked on requests, not on stored projects). Cloud jobs check the provider key and the per-job budget before the first request.

## Layout

```
backend/app/
  main.py            FastAPI routes, static mounts (/files → projects/, / → frontend/dist)
  config.py          paths, model names, sizes, timings (env-overridable), HF_TOKEN loader
  schemas.py         Pydantic models: *Draft (LLM output) vs stored Project/Story/Shot
  storage.py         projects/<id>/project.json (atomic writes)
  jobs.py            single-worker async job queue, cancel, WS broadcast
  workflows.py       ComfyUI API-format graphs built in code (Graph/out helpers)
  comfy_client.py    upload / run / download / free
  ollama_client.py   chat_json with JSON-schema output; free_comfy()
  openai_client.py   same interface over Chat Completions (structured output, images for vision); also inference servers
  llm.py             which LLM does what (script writer, keyframe check) from Settings; free_local() unloads Ollama only if used
  ollama_service.py  starts/stops the DramaGen-Ollama service (sc.exe) so it only runs while a setting uses it
  cloud_video.py     fal.ai / Replicate image-to-video: catalogue, request mapping, queue polling, download
  settings_store.py  data/settings.json (LLM providers, inference servers, OpenAI/fal/Replicate keys — never returned to clients)
  deps.py            shared route helpers (load_project/load_series/ensure_idle)
  routes_series.py   /api/series… + /api/projects/{id}/sync-characters
  routes_insights.py /api/analytics/…, /api/system, /api/logs
  routes_publish.py  /api/publish/…, /api/projects/{id}/publish…, /api/cleanup/…
  publish.py         publish render, SRT, package, cleanup logic
  metrics.py         data/metrics.jsonl run log (job + step records)
  compare.py         CLI: render the same shots with several video models + HTML comparison page
  cli.py             CLI: generate a script without the server
  prompts/*.md       LLM prompts (editable text)
  pipeline/*.py      stages (see table)
backend/tests/       pytest (fake LLM, mocked OpenAI, real ffmpeg assembly)
frontend/src/        React + Vite + TS + Tailwind v4 + shadcn/ui
  App.tsx            hash router + bottom dock (components/AppDock.tsx)
  api.ts             typed API client (all response types)
  pages/             Series, Episode, Analytics, Publish, Settings
  components/ui/     shadcn components (after `npx shadcn add`, run `npm run ui:fix`)
  components/{series,episode,analytics,publish}/   page parts
  lib/               router.ts, jobs.tsx (live job context), utils.ts
scripts/             model downloads, Windows service install, launchers, smoke tests
docs/                guides (neowhite-hostname.md), PROJECT_OVERVIEW.md
projects/            generated data — never commit, never bulk-delete
logs/                service logs (Servy)
```

## Environment (this PC)

| Thing | Where / value |
|---|---|
| OS / GPU / RAM | Windows 11, RTX 3060 **12 GB**, **16 GB RAM** (+17 GB pagefile). RAM is the tightest limit |
| ComfyUI | `D:\ComfyUI`, venv `D:\ComfyUI\venv` (Py 3.13, torch cu128). Custom nodes: Manager, IPAdapter_plus, VideoHelperSuite, ComfyUI-GGUF |
| Backend venv | `backend\.venv` — **Python 3.10** (spaCy/Kokoro have no 3.13 wheels) |
| Frontend | Node 22; `npm run build` → `frontend/dist` (served by the backend) |
| ffmpeg | winget Gyan.FFmpeg (`assemble.find_tool` also checks the WinGet Links folder) |
| Ollama models | `qwen2.5:14b-instruct-q4_K_M`, `qwen2.5vl:7b` in `C:\Users\User\.ollama\models` |
| Services (Servy) | `DramaGen-API` (0.0.0.0:8000), `DramaGen-ComfyUI` (127.0.0.1:8188), `DramaGen-Ollama` (127.0.0.1:11434) — auto-start, logs in `logs/` |
| LAN | `http://192.168.0.212:8000` (hostname plan: `neowhite`, see docs) |
| HF downloads | use machine env `HF_TOKEN`; Xet disabled; DNS drops intermittently → script retries |

## Commands

```powershell
# deploy everything (tests -> UI build -> swap dist -> restart API -> verify -> git tag); asks for UAC itself
deploy.cmd                          # or: deploy.cmd -Message "what changed"  (commits first)
deploy.cmd -CheckOnly               # CI only, no restart, no admin (safe for agents to run)
deploy.cmd -Rollback                # previous UI build back (frontend\dist.prev)
#  log: logs\deploy\deploy_<ts>.log, history: logs\deploy\history.log

# tests (backend venv)
cd backend; .venv\Scripts\python.exe -m pytest -q

# build the UI after any frontend change (the service serves frontend/dist)
cd frontend; npm run build

# restart after backend changes — needs an Administrator shell (or Servy Manager)
Restart-Service DramaGen-API        # also: DramaGen-ComfyUI, DramaGen-Ollama

# local Ollama off/on by hand (the API does it itself when Settings → Language models change); admin
powershell -ExecutionPolicy Bypass -File scripts\set_ollama_service.ps1 -Mode Off   # or -Mode Auto

# models
D:\ComfyUI\venv\Scripts\python.exe scripts\download_models.py [wan14b] [ltx23] [ltx23hq]

# compare video models on the same shots
cd backend; .venv\Scripts\python.exe -m app.compare <project_id> --shots s05,s06,s12 --models wan5b,wan14b,ltx23 --seconds 4
#  -> http://<pc>:8000/files/<project_id>/compare/index.html

# script only, no server
cd backend; .venv\Scripts\python.exe -m app.cli "premise" --genre revenge --seconds 60
```

UI dev with hot reload: `cd frontend; npm run dev` → http://localhost:5173 (proxies /api, /files, /ws to :8000).

## Rules and gotchas

- **The GPU is shared.** Free ComfyUI (`Comfy.free()` / `free_comfy()`) before Ollama calls, and unload Ollama (`llm.free_local()`) before ComfyUI work. Run one model family at a time. The job queue already has a single worker; keep it that way. LLMs and video on an inference server don't touch the local GPU: skip the freeing there (check `isinstance(llm, Ollama)`).
- **Local Ollama may be stopped on purpose** when scripts and keyframe checks run on a server (`ollama_service`). Never call Ollama directly from a stage; go through `llm.script_llm()` / `llm.vision_llm()` / `llm.free_local()`.
- **16 GB RAM:** keep big models at ≤Q4 GGUF and prefer GGUF text encoders. LTX-2.5 and MiniMax-H3 do not fit until RAM is ≥32 GB.
- **Don't start manual uvicorn/ComfyUI/Ollama** on 8000/8188/11434; the Servy services own those ports. Restarting a service needs admin, so ask the user.
- **PowerShell 5.1:** don't use `$ErrorActionPreference="Stop"` around native exes that log to stderr (ComfyUI); `&&` isn't available.
- **ComfyUI workflows** live in `workflows.py` as code, not JSON files. Check node input names with `GET http://127.0.0.1:8188/object_info/<Node>` before adding nodes. Wan needs 4k+1 frames, LTX 8k+1; sizes are multiples of 16 (Wan) / 32 (LTX; 64 with upscale).
- **Data safety:** never delete projects, models or user-edited files. Generated assets use seed-suffixed names, so regenerating adds files and doesn't overwrite.
- **Keyframes:** keep IPAdapter `start_at` ≥ 0.3 on tall frames (0 gives stacked-panel collages); `visuals.is_collage` re-rolls the ones that slip through.
- **Secrets:** the OpenAI, fal.ai and Replicate keys live only in `data/settings.json` / env (FAL_KEY, REPLICATE_API_TOKEN); API responses expose a masked hint only. HF_TOKEN comes from the machine env; never print it.
- **Jobs reload the project** when they start, and story edits are blocked (409) while a job runs.
- Keep code style: terse comments, `Graph`/`out` helpers, Pydantic models, no new frameworks without a reason.
- **UI: always use shadcn/ui components** (`frontend/src/components/ui/`, add missing ones with `npx shadcn@latest add <name>`), styled with Tailwind and the theme tokens in `src/index.css`. Icons: lucide-react. Charts: the shadcn `chart` component. Don't hand-roll widgets or add global CSS for elements.
- **Git:** local repo on `main`, no remote. `.gitignore` keeps out `projects/`, `data/` (OpenAI key), `logs/`, venvs, `node_modules`, `frontend/dist`. Commit each finished change with a clear message; `core.autocrlf=false` (files are LF).
- After changing behaviour, run pytest, rebuild the UI if needed, and update `docs/PROJECT_OVERVIEW.md` (status) and `PLAN.md` (history/benchmarks).
