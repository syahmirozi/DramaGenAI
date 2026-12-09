# AGENTS.md — DramaGenAI

Guide for any AI coding agent (Claude Code, Codex, Cursor, …) working in this repo.
Status, roadmap and decisions: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md). Build history and benchmarks: [PLAN.md](PLAN.md).

## What this is

An **AI short-drama generator** as a **desktop app** (Tauri): premise → script → character sheets → keyframes → video clips → voices → a vertical 1080×1920 MP4 with subtitles. At startup the user picks where **every** model runs:

- **This PC (local):** Ollama (scripts, tags, keyframe check), ComfyUI (sheets, keyframes, plates, cover, video), Kokoro (voices). The app starts Ollama + ComfyUI as child processes and stops them when it closes. No Windows services any more.
- **Claude + this PC (claude):** the Claude Code CLI (`claude -p`, the user's own login) writes scripts, series, tags and checks keyframes (it reads images); ComfyUI (images + local video models) and Kokoro run on the PC. Ollama never starts, so the GPU and RAM are free for ComfyUI.
- **Claude + server (claude_server):** Claude Code writes and checks (as in Claude mode); images, voices and video run on the servers (only the image + tts roles and a video model are needed there). Nothing heavy on the PC.
- **Inference server (server):** the user's vLLM / vLLM-Omni servers (2× DGX Spark on the LAN): one server + model per job (script, vision, image, tts) and video models switched on per server. Nothing heavy runs on the PC.

After the choice, the app **checks and installs** everything that mode needs on this PC (`provision.py`, groups in `models_manifest.py`): ComfyUI nodes + models, the audio engine, Ollama models (local mode). Everything the app makes lives in the **data folder** the user picks (`home.py`; pointer `%APPDATA%\DramaGenAI\home.json`): `data/`, `logs/`, `projects/`, `engines/`.

The React UI is phone-first and can also be served on the LAN (Settings → "Open on phones").

```mermaid
flowchart LR
  APP[Tauri shell<br/>desktop/src-tauri] -->|starts python -m app.desktop| API
  UI[React UI<br/>frontend/dist] <-->|REST + WS /ws/jobs| API[FastAPI backend<br/>:8000]
  API -->|local mode: child processes| OL
  API -->|local mode: child processes| CU
  API --> OL[Ollama :11434<br/>qwen2.5:14b script, qwen2.5vl:7b QC]
  API -.claude mode: claude -p per request.-> CC[Claude Code CLI<br/>scripts, tags, keyframe check]
  API -.server mode.-> SRV[Inference servers<br/>vLLM / vLLM-Omni, e.g. DGX Spark<br/>chat, vision, /v1/images, /v1/audio/speech, /v1/videos]
  API -->|API-format workflows| CU[ComfyUI :8188<br/>SDXL, IPAdapter, Wan, LTX]
  API -->|child process :8190| TTS[Audio engine<br/>own venv: Kokoro + Qwen3-TTS<br/>design + clone]
  API --> FF[ffmpeg assembly]
  API --> FS[(projects/&lt;id&gt;/project.json + media)]
```

### Pipeline stages (`backend/app/pipeline/`)

| Stage | File | Engine | Output |
|---|---|---|---|
| script | `script.py` | Ollama (or OpenAI); 2 schema-constrained calls (outline+beats → shot list) with issue-feedback retries. The **format** (`formats.py`: drama, ad, documentary, narrated story) picks the system prompt (`prompts/system_<format>.md`), appends `prompts/format_<format>.md` (+ the ad brief) to every script prompt and sets the checks (cast size, narration in most shots, a word budget for narrated formats, product shots for ads) | `Story` in project.json |
| portraits (sheets) | `sheets.py` | LLM tags, then SDXL: face close-up → full-body front (face IPA) → back (outfit IPA) + side-by-side composite, per character look | `characters/<cid>_<look>_<view>_<seed>.png` |
| keyframes | `visuals.py` | SDXL + per-person region prompts (tags) + IPAdapter face (sheet face) and outfit (sheet front) in strip masks, from 30% of the steps; collage check; qwen2.5vl QC incl. identity vs the sheet, retry ≤2 | `keyframes/<shot>_<seed>.png` |
| voice sheets | `voice_sheets.py` | Qwen3-TTS VoiceDesign from `voice_style` (audio engine) or the server's voice-design role; series level, copied into episodes | `characters/<cid>_voice_<seed>.wav` |
| voices | `voice.py` | Clone every line from the sample: Qwen3-TTS Base (audio engine) or the server's clone TTS (Qwen3-TTS Base, **Higgs TTS 3** with `<|emotion:…|>` tags); else Kokoro / server speakers | `audio/<shot>_<n>.wav` |
| sound | `sound.py` | ACE-Step 1.5 score per episode (unless music was uploaded): ComfyUI on this PC, or the optional server "music" role (ACE-Step's own API server); HunyuanVideo-Foley per clip (ComfyUI, this PC only) | `music/score_<seed>.flac`, `sfx/<shot>_<seed>.flac` |
| clips | `motion.py` | Video model from `VIDEO_MODELS` (see below) | `clips/<shot>_<model>_<seed>.mp4` |
| assemble | `assemble.py` | ffmpeg: per-shot segments → concat → voice timeline + Foley (under the dialogue) + ASS subtitles + music | `output/<timestamp>.mp4` |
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
| `vace` | Wan 2.1 VACE 14B Q4_K_S GGUF + lightx2v LoRA (6 steps): keyframe pinned as frame 0, the shot's people's sheet fronts stitched as the reference image | 480×864 @16 | not benchmarked yet |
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
  provision.py       startup check + installs (resumable HF downloads, nodes, uv venv, Ollama pulls); CLI: python -m app.provision [group…]
  models_manifest.py every installable group (data only; scripts/download_models.py reads it too)
  server_needs.py    what the servers still need for the mode (ok / pick / missing + the `vllm serve` command: vLLM can't load models over HTTP)
  transfer.py        export a series (+ episodes) / standalone drama as a .zip, import it (never overwrites: a taken id gets a new one)
  home.py            data folder choice (pointer file), copies settings on switch, never moves projects
  audio_engine.py    client for engines/audio_server.py (:8190, Kokoro + Qwen3-TTS, same API as vLLM-Omni speech)
  claude_client.py   same interface over the Claude Code CLI (`claude -p`, stream-json in/out, --json-schema, no tools/settings/session)
  pipeline/formats.py  formats (drama / ad / documentary / narrated story): prompts, checks, ad brief + product photo + logo lookup
  llm.py             script writer + keyframe checker for the current mode; free_local() unloads Ollama (local mode only)
  runtime.py         startup choice (local/claude/server): starts/stops Ollama + ComfyUI as child processes, CLI + server checks
  server_media.py    server mode images (/v1/images/generations, /v1/images/edits with references) and voices (/v1/audio/speech); music via ACE-Step's API server (/release_task, /query_result)
  desktop.py         entry point the Tauri shell runs (python -m app.desktop, or the frozen dramagen-backend.exe): uvicorn on :8000
  cloud_video.py     fal.ai / Replicate image-to-video: catalogue, request mapping, queue polling, download
  settings_store.py  data/settings.json (mode, server roles + voices, servers, local engine paths, workspace, keys — never returned)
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
scripts/             build_desktop.ps1 (build.cmd), backend.spec (PyInstaller: backend + UI + prompts + ffmpeg, no Kokoro/torch),
                     model downloads, uninstall_services.ps1 (old services), smoke tests
engines/             audio_server.py (runs in <data>/engines/audio/.venv, Python 3.10); the venv, uv and voice models are installed there (ignored)
desktop/             Tauri v2 shell: src-tauri/ (Rust, starts the backend, stops it on close), splash/ (shown while it starts)
docs/                guides (neowhite-hostname.md), PROJECT_OVERVIEW.md
projects/            generated data (default workspace; Settings → Workspace folder) — never commit, never bulk-delete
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
| Desktop app | Tauri shell starts the backend (`backend\.venv`, :8000); local mode starts Ollama (:11434) and ComfyUI (:8188) as children; logs in `logs/` (api, ollama, comfyui). Old Servy services: remove with `scripts\uninstall_services.ps1` (admin) |
| Rust | rustup in `%USERPROFILE%\.cargo\bin` (MSVC toolchain) for the Tauri shell |
| Inference servers | DGX Spark 1 `http://192.168.0.201:8000/v1` (vLLM-Omni 0.34; serves MiniMax-H3 as of 2026-12-08); second Spark: unknown |
| LAN | `http://192.168.0.212:8000` (hostname plan: `neowhite`, see docs) |
| HF downloads | use machine env `HF_TOKEN`; Xet disabled; DNS drops intermittently → script retries |

## Commands

```powershell
# build the shareable installer (tests -> UI -> frozen backend -> Tauri NSIS installer in desktop/src-tauri/target/release/bundle/nsis).
# Installed app: no Python needed; data, projects and logs in %USERPROFILE%\DramaGenAI (the program installs to %LOCALAPPDATA%\DramaGenAI); local-mode voices need a source install (no Kokoro)
build.cmd
build.cmd -CheckOnly                # tests + UI build + cargo check (safe for agents to run)
#  log: logs\build\build_<ts>.log

# run the app from source (Tauri dev window; starts the backend itself)
cd desktop; npm install; npm run dev

# tests (backend venv)
cd backend; .venv\Scripts\python.exe -m pytest -q

# build the UI after any frontend change (the backend serves frontend/dist); restart the app after backend changes
cd frontend; npm run build

# remove the old Windows services once (Administrator PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\uninstall_services.ps1

# models
D:\ComfyUI\venv\Scripts\python.exe scripts\download_models.py [wan14b] [ltx23] [qwenedit] [vace] [music] [foley]
cd backend; .venv\Scripts\python.exe -m app.provision [voices] [music] …   # what the startup check does (default: what the saved mode needs)

# compare video models on the same shots
cd backend; .venv\Scripts\python.exe -m app.compare <project_id> --shots s05,s06,s12 --models wan5b,wan14b,ltx23 --seconds 4
#  -> http://<pc>:8000/files/<project_id>/compare/index.html

# script only, no server
cd backend; .venv\Scripts\python.exe -m app.cli "premise" --genre revenge --seconds 60
```

UI dev with hot reload: `cd frontend; npm run dev` → http://localhost:5173 (proxies /api, /files, /ws to :8000).

## Rules and gotchas

- **Formats** (`Project.format`, `Series.format`; episodes inherit it): `drama` prompts are untouched (`formats.rules("drama") == ""`). Ads keep an `AdBrief` (product, brand, description, selling points, audience, CTA, `photos`, `logo`) on the series (episodes read it via `formats.brief_of`) or on a standalone project; files live in `product/`. Shots with `product: true` get the first photo as a "Picture n" reference (Qwen-Edit / server) or the description in words (SDXL); assembly appends a 3 s end card (logo + brand/product + CTA). Narrated formats get ~5.5 s shots and a word budget (`script.word_budget`).

- **The GPU is shared.** Free ComfyUI (`Comfy.free()` / `free_comfy()`) before Ollama calls, and unload Ollama (`llm.free_local()`) before ComfyUI work. Run one model family at a time. The job queue already has a single worker; keep it that way. LLMs and video on an inference server don't touch the local GPU: skip the freeing there (check `isinstance(llm, Ollama)`).
- **Mode helpers:** `settings_store.on_pc(mode)` (local, claude), `on_server(mode)` (server, claude_server), `claude_text(mode)` (claude, claude_server), `required_roles(mode)`. Use them, not string compares.
- **Every model follows the mode** (`settings_store.Settings.mode`, chosen at startup). Never call Ollama/ComfyUI/Kokoro or a server directly from a stage: go through `llm.script_llm()` / `llm.vision_llm()` / `llm.free_local()`, `server_media.image()` / `server_media.speech()`, and branch on `mode == "server"` for ComfyUI work (`settings_store.on_pc(mode)` = local or Claude mode: ComfyUI, Kokoro and local video models). In server mode Ollama and ComfyUI are not running; in Claude mode Ollama isn't. Never compare `mode == "local"` to mean "media on this PC".
- **Claude mode** runs one `claude -p` per LLM request from an empty `data/claude_cwd` with `--tools "" --setting-sources ""` and `--no-session-persistence`. The login is the CLI's (subscription or its own API key); never pass or store a key. Retries are folded into one user turn (`claude_client.to_turn`).
- **Local image model** (`settings.local.image_model`): `sdxl` (SDXL + IPAdapter) or `qwen_edit` (Qwen-Image-Edit-2511 GGUF, Q3_K_S on 16 GB RAM, + 4-step Lightning LoRA in ComfyUI, `workflows.qwen_edit`). `qwen_edit` takes the server-mode path (`settings_store.ref_images`): same prompts and reference chains, `server_media.image` renders them in ComfyUI, max 3 pictures per request (the plate is dropped when 3 people fill them).
- **GPU sharing with audio:** Qwen3-TTS runs in the audio engine; `llm.free_local()` also calls its `/free` before ComfyUI work, and `voice.py` frees ComfyUI (and Ollama) before cloning lines. Kokoro is CPU.
- **Tests never install:** `conftest._no_real_installs` stubs `Provisioner.install/start` (except in `test_provision.py`).
- **Server mode images** use reference editing: people's sheet views and the location plate are uploaded as "Picture 1..N" and named that way in the prompt (`visuals.server_shot_prompt`, `sheets.server_view_prompt`).
- **16 GB RAM:** keep big models at ≤Q4 GGUF and prefer GGUF text encoders. LTX-2.5 and MiniMax-H3 do not fit until RAM is ≥32 GB. Qwen-Image-Edit runs as Q3_K_S here (`workflows.qwen_edit_unet`).
- **Don't chain two huge model families in one ComfyUI life** (e.g. interrupt LTX-2.3, `/free`, then Qwen-Edit): unloading moves the GGUF weights back to RAM first; on 2026-12-09 ComfyUI reached 48 GB virtual and Windows ran out of memory. Restart ComfyUI between them.
- **Hung WMI after a crash:** Python 3.13 (ComfyUI) calls WMI when torch loads, so ComfyUI hangs silently. `runtime._wmi_ok` reports it; fix with `scripts\restart_wmi.ps1` (admin) or a reboot.
- **Finding ComfyUI** (`comfy_detect.py`): at start (local/Claude mode) when the configured one isn't there, and from Settings → Find ComfyUI: running ones on 8188/8189/8288, then installs on disk (`comfy` on PATH, usual folders, ComfyUI Desktop folders, two levels under each drive) with main.py + a Python next to them. The first hit is saved to Settings. Tests stub `detect` and pin `COMFY_URL`.
- **Other ComfyUI installs (Desktop, portable):** Settings → This PC → ComfyUI URL. A running ComfyUI is used as is; `provision.discover_comfy` asks it (`GET /internal/folder_paths`) where models and custom_nodes go and looks for its Python next to that folder (`.venv`, `venv`, `python_embeded`); without one, nodes are left to ComfyUI Manager with a message. No ComfyUI anywhere → no ComfyUI downloads, a clear message instead.
- **Ports:** the app uses 8000 (API), 11434 (Ollama), 8188 (ComfyUI). In local mode it reuses an engine that already listens there and never stops one it didn't start. Don't start extra copies while the app runs.
- **PowerShell 5.1:** don't use `$ErrorActionPreference="Stop"` around native exes that log to stderr (ComfyUI); `&&` isn't available.
- **ComfyUI workflows** live in `workflows.py` as code, not JSON files. Check node input names with `GET http://127.0.0.1:8188/object_info/<Node>` before adding nodes. Wan needs 4k+1 frames, LTX 8k+1; sizes are multiples of 16 (Wan) / 32 (LTX; 64 with upscale).
- **Data safety:** never delete projects, models or user-edited files. Generated assets use seed-suffixed names, so regenerating adds files and doesn't overwrite.
- **Keyframes:** keep IPAdapter `start_at` ≥ 0.3 on tall frames (0 gives stacked-panel collages); `visuals.is_collage` re-rolls the ones that slip through.
- **Secrets:** the OpenAI, fal.ai and Replicate keys live only in `data/settings.json` / env (FAL_KEY, REPLICATE_API_TOKEN); API responses expose a masked hint only. HF_TOKEN comes from the machine env; never print it.
- **Jobs reload the project** when they start, and story edits are blocked (409) while a job runs.
- Keep code style: terse comments, `Graph`/`out` helpers, Pydantic models, no new frameworks without a reason.
- **UI: always use shadcn/ui components** (`frontend/src/components/ui/`, add missing ones with `npx shadcn@latest add <name>`), styled with Tailwind and the theme tokens in `src/index.css`. Icons: lucide-react. Charts: the shadcn `chart` component. Don't hand-roll widgets or add global CSS for elements.
- **Git:** `main`, remote `origin` on GitHub (push only when the user asks). `.gitignore` keeps out `projects/`, `data/` (OpenAI key), `logs/`, venvs, `node_modules`, `frontend/dist`. Commit each finished change with a clear message; `core.autocrlf=false` (files are LF).
- After changing behaviour, run pytest, rebuild the UI if needed, and update `docs/PROJECT_OVERVIEW.md` (status) and `PLAN.md` (history/benchmarks).
